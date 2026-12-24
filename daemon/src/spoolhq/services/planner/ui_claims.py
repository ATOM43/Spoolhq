"""What the design run says about the code that exists, and where its last spec and that
code differ: the facts to check it against, and what the record keeps of it.

The files come from git's index, so a merged or staged change counts and a file's date
doesn't. File names, routes and the agent's answer are untrusted.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, TypeAdapter, ValidationError

from spoolhq.core.globs import glob_matches
from spoolhq.services.git import GitError, run_git
from spoolhq.services.planner.model import PlannerError, one_line
from spoolhq.services.projects import Project
from spoolhq.services.uispec import Problem, UiSpec, check_routes, route_parts

RECORD_FILE = ".spoolhq/ui-spec.json"
UI_ENDINGS = (
    ".tsx",
    ".jsx",
    ".vue",
    ".svelte",
    ".astro",
    ".html",
    ".jinja",
    ".j2",
    ".erb",
    ".blade.php",
    ".dart",
    ".qml",
    ".ui",
    ".xaml",
)
MAX_DIFFERENCE = 200
SHELL = "shell"


# --- the repository's files -------------------------------------------------------------


@dataclass(frozen=True)
class RepoFiles:
    """The regular files in the index; links and submodules are not among them."""

    tracked: frozenset[str]
    ui: tuple[tuple[str, str], ...]
    """The path and git object id of each file that looks like UI code, without the
    tests, sorted."""


def repo_files(settings: Project) -> RepoFiles:
    """Raises PlannerError when git can't list them."""
    try:
        listing = run_git(["ls-files", "-s", "-z"], settings.repo_path).check().stdout
    except GitError as exc:
        raise PlannerError(f"cannot list the repository's files: {exc}") from exc
    return _files(listing, tuple(settings.gates.test_paths))


@lru_cache(maxsize=8)  # the plan banner asks for it again and again
def _files(listing: str, test_paths: tuple[str, ...]) -> RepoFiles:
    ids: dict[str, str] = {}
    for entry in listing.split("\0"):
        info, _, path = entry.partition("\t")
        if info.startswith("100"):
            ids[path] = info.split(" ")[1]
    ui = sorted(
        (path, blob)
        for path, blob in ids.items()
        if path.lower().endswith(UI_ENDINGS) and not any(glob_matches(g, path) for g in test_paths)
    )
    return RepoFiles(frozenset(ids), tuple(ui))


def route_problems(settings: Project, spec: UiSpec, files: RepoFiles) -> list[Problem]:
    """The notes on routes that no UI file mentions. Raises PlannerError."""
    parts = tuple(sorted(set(route_parts(spec).values())))
    try:
        return check_routes(spec, _mentioned(settings.repo_path, parts, files.ui))
    except GitError as exc:
        raise PlannerError(f"cannot search the repository's files: {exc}") from exc


@lru_cache(maxsize=8)
def _mentioned(
    repo: Path, parts: tuple[str, ...], ui: tuple[tuple[str, str], ...]
) -> frozenset[str]:
    """Which of ``parts`` are in the path or the text of a file in ``ui``, as fixed text."""
    paths = {path for path, _ in ui}
    endings = [f":(icase)*{ending}" for ending in UI_ENDINGS]
    found = set()
    for part in parts:
        if not any(part in path for path in paths):
            args = ["grep", "--cached", "-l", "-z", "-I", "-F", "-e", part, "--", *endings]
            result = run_git(args, repo)
            if result.returncode > 1:  # 1 is "no match"
                result.check()
            if paths.isdisjoint(result.stdout.split("\0")):
                continue
        found.add(part)
    return frozenset(found)


# --- where the last spec and the code differ --------------------------------------------


def _line(value: str) -> str:
    value = one_line(value)
    if not 0 < len(value) <= MAX_DIFFERENCE:
        raise ValueError(f"must have 1 to {MAX_DIFFERENCE} characters, not {len(value)}")
    return value


class Difference(BaseModel):
    """One place where the last spec says one thing and the code does another."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    screen: str
    """An id from the last spec, or ``shell``."""
    spec: Annotated[str, AfterValidator(_line)]
    code: Annotated[str, AfterValidator(_line)]

    def __str__(self) -> str:
        where = one_line(self.screen)
        return f"difference in {where}: the last spec says '{self.spec}', the code '{self.code}'"


_DIFFERENCES = TypeAdapter(tuple[Difference, ...])


def read_differences(
    block: str | None, previous: UiSpec, spec: UiSpec | None
) -> tuple[tuple[Difference, ...], list[str]]:
    """The answer's ``<differences>`` block, and what is wrong with it: ``previous`` is the
    last spec, ``spec`` the answer's (None when it has errors of its own)."""
    if block is None:
        return (), ["no <differences> block in the final message"]
    try:
        differences = _DIFFERENCES.validate_json(block)
    except ValidationError as exc:
        return (), [
            f"<differences> {'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
    listed = {difference.screen for difference in differences}
    known = {screen.id for screen in previous.screens}
    errors = [
        f"<differences>: {one_line(name)[:MAX_DIFFERENCE]!r} is neither a screen of the last "
        f"spec nor {SHELL!r}"
        for name in sorted(listed - known - {SHELL})
    ]
    if spec is not None:
        routes = {screen.id: screen.route for screen in spec.screens}
        for screen in previous.screens:
            if screen.id in listed:
                continue
            if screen.id not in routes:
                why = "is in the last spec and not in the new one"
            elif routes[screen.id] != screen.route:
                was, now = screen.route or "none", routes[screen.id] or "none"
                why = f"had the route {was} in the last spec and has {now} now"
            else:
                continue
            errors.append(f"<differences>: screen {screen.id!r} {why}: add an entry that says why")
    return differences, errors


# --- the record -------------------------------------------------------------------------


def read_record(workspace: Path) -> dict[str, Any]:
    """``ui-spec.json``; a missing or unreadable one records nothing."""
    try:
        data = json.loads((workspace / RECORD_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def recorded_differences(workspace: Path, draft: bytes) -> Sequence[Difference]:
    """What the design run that wrote ``draft`` listed; nothing once the draft is edited."""
    record = read_record(workspace)
    if record.get("draft") != hashlib.sha256(draft).hexdigest():
        return ()
    try:
        return _DIFFERENCES.validate_json(json.dumps(record.get("differences", [])))
    except ValidationError:
        return ()

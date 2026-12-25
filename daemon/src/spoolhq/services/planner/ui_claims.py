"""What the design run says about the code that exists: the facts to check it against, what
it is told of the last spec, and what the record keeps of it.

The files come from git's index, so a merged or staged change counts and a file's date
doesn't. File names, routes and the agent's answer are untrusted.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from spoolhq.core.globs import glob_matches
from spoolhq.services.git import GitError, run_git
from spoolhq.services.planner.model import PlannerError, one_line
from spoolhq.services.projects import Project
from spoolhq.services.uispec import Problem, UiSpec, check_routes, fixed_part, route_parts

UI_SPEC_FILE = "UI.md"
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
ROUTE_ENDINGS = (".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte")
"""Files that can hold a route."""


# --- the repository's files -------------------------------------------------------------


@dataclass(frozen=True)
class RepoFiles:
    """The regular files in the index; links and submodules are not among them."""

    tracked: frozenset[str]
    ui: tuple[tuple[str, str], ...]
    """The path and git object id of each file that looks like UI code, without the
    tests, sorted."""
    code: tuple[tuple[str, str], ...]
    """The same for the files that can hold a route."""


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
    kept = [
        (path, blob)
        for path, blob in sorted(ids.items())
        if path.lower().endswith((*UI_ENDINGS, *ROUTE_ENDINGS))
        and not any(glob_matches(g, path) for g in test_paths)
    ]
    ui, code = (
        tuple(file for file in kept if file[0].lower().endswith(endings))
        for endings in (UI_ENDINGS, ROUTE_ENDINGS)
    )
    return RepoFiles(frozenset(ids), ui, code)


def route_problems(settings: Project, spec: UiSpec, files: RepoFiles) -> list[Problem]:
    """The notes on routes that no UI file mentions. Raises PlannerError."""
    parts = tuple(sorted(set(route_parts(spec).values())))
    try:
        return check_routes(spec, _mentioned(settings.repo_path, parts, files.ui))
    except GitError as exc:
        raise PlannerError(f"cannot search the repository's files: {exc}") from exc


def earlier_decisions(
    settings: Project, last: UiSpec, files: RepoFiles, routes: Sequence[str]
) -> str | None:
    """What the next design run is told of ``last``: every screen's id and route, the
    assumptions, and the new screens that aren't built yet. Never what it says about the
    app as it was, which the agent would copy. ``routes`` are the ones found in the code.
    Raises PlannerError."""
    if not last.screens:
        return None
    planned = {
        s.id: part for s in last.screens if s.status == "new" and (part := fixed_part(s.route))
    }
    try:
        built = _mentioned(settings.repo_path, tuple(sorted(set(planned.values()))), files.ui)
    except GitError as exc:
        raise PlannerError(f"cannot search the repository's files: {exc}") from exc
    built |= {part for route in routes for part in route.split("/")}
    return "\n\n".join(
        [
            "\n".join(f"- {screen.id}: {screen.route or 'none'}" for screen in last.screens),
            *(section.text.strip() for section in last.shared if section.name == "Assumptions"),
            *(
                s.text.strip()
                for s in last.screens
                if s.id in planned and planned[s.id] not in built
            ),
        ]
    )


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


# --- the record -------------------------------------------------------------------------


def read_record(workspace: Path) -> dict[str, Any]:
    """``ui-spec.json``; a missing or unreadable one records nothing."""
    try:
        data = json.loads((workspace / RECORD_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def recorded_changes(workspace: Path, draft: bytes) -> Sequence[str]:
    """What the design run that wrote ``draft`` changed; nothing once the draft is edited."""
    record = read_record(workspace)
    changes = record.get("changes")
    if record.get("draft") != hashlib.sha256(draft).hexdigest() or not isinstance(changes, list):
        return ()
    return [one_line(change) for change in changes if isinstance(change, str)]

"""The routes that code finds in the repository, and the design run's answer about each.

Only what is written as plain text or as a folder can be found: a ``path`` with a literal
string, and the page files of Next.js and SvelteKit. Everything found is untrusted.
"""

import json
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, TypeAdapter, ValidationError

from spoolhq.services.git import GitError, run_git
from spoolhq.services.planner.model import PlannerError, one_line
from spoolhq.services.planner.ui_claims import ROUTE_ENDINGS, RepoFiles
from spoolhq.services.projects import Project
from spoolhq.services.uispec import UiSpec

MAX_ROUTES = 60
MAX_ROUTE_CHARS = 200
MAX_REASON = 200
# An attribute has no spaces around its "=", which tells it from ``path = "x"`` in code.
_PATH_RE = re.compile(
    r"""(?<![\w$.:-])(?<!const\ )(?<!let\ )(?<!var\ )
        (?:(["']?)path\1\s*:\s*|path=\{?\s*)
        (["'`])((?:(?!\2)[^\\\n]|\\.)*)\2""",
    re.VERBOSE,
)
_CANDIDATE = "path[\"']?[[:space:]]*[:=]"
_PAGE_RE = re.compile(
    r"(?:^|.*?/)(?:app/(?P<next>(?:.*/)?)page\.(?:tsx|jsx|ts|js)"
    r"|routes/(?P<kit>(?:.*/)?)\+page\.svelte)"
)


@dataclass(frozen=True)
class FoundRoute:
    route: str
    files: tuple[str, ...]


def _is_route(value: str) -> bool:
    return (
        0 < len(value) <= MAX_ROUTE_CHARS
        and value != "*"
        and not any(char.isspace() for char in value)
        and "${" not in value  # a template with a variable, not a literal
        and value != "/api"
        and not value.startswith("/api/")
    )


def _page_route(path: str) -> str | None:
    """The route of a page file: its folders, without groups (``(shop)``) and slots
    (``@modal``), which are not part of the address."""
    if not (page := _PAGE_RE.fullmatch(path)):
        return None
    folders = (page["next"] or page["kit"] or "").split("/")
    kept = [f for f in folders if f and not (f[0] == "(" and f[-1] == ")") and f[0] != "@"]
    return "/" + "/".join(kept)


def found_routes(settings: Project, files: RepoFiles) -> tuple[FoundRoute, ...]:
    """Every route in ``files.code``, sorted, each with its files. Raises PlannerError."""
    try:
        return _found(settings.repo_path, files.code)
    except GitError as exc:
        raise PlannerError(f"cannot search the repository's files: {exc}") from exc


@lru_cache(maxsize=8)
def _found(repo: Path, code: tuple[tuple[str, str], ...]) -> tuple[FoundRoute, ...]:
    routes: dict[str, set[str]] = defaultdict(set)
    endings = [f":(icase)*{ending}" for ending in ROUTE_ENDINGS]
    args = ["grep", "--cached", "-l", "-z", "-I", "-E", "-e", _CANDIDATE, "--", *endings]
    result = run_git(args, repo)
    if result.returncode > 1:  # 1 is "no match"
        result.check()
    candidates = set(result.stdout.split("\0"))
    for path, blob in code:
        if (page := _page_route(path)) is not None and _is_route(page):
            routes[page].add(path)
        if path in candidates:
            text = run_git(["cat-file", "blob", blob], repo).check().stdout
            for match in _PATH_RE.finditer(text):
                if _is_route(match[3]):
                    routes[match[3]].add(path)
    return tuple(FoundRoute(route, tuple(sorted(routes[route]))) for route in sorted(routes))


# --- the answer's <routes> block --------------------------------------------------------


def _reason(value: str | None) -> str | None:
    value = one_line(value) if value is not None else ""
    if len(value) > MAX_REASON:
        raise ValueError(f"has {len(value)} characters, at most {MAX_REASON}")
    return value or None


class RouteNote(BaseModel):
    """What the agent said about one found route: its screen, or why it has none."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    route: str
    screen: str | None = None
    reason: Annotated[str | None, AfterValidator(_reason)] = None


_NOTES = TypeAdapter(tuple[RouteNote, ...])


def read_routes(
    block: str | None, routes: Sequence[str], spec: UiSpec | None
) -> tuple[tuple[RouteNote, ...], list[str]]:
    """The ``<routes>`` block, and what is wrong with it: ``routes`` are the ones the agent
    got, ``spec`` its answer's (None when it has errors of its own)."""
    if block is None:
        return (), ["no <routes> block in the final message"]
    try:
        notes = _NOTES.validate_json(block)
    except ValidationError as exc:
        return (), [
            f"<routes> {'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
    listed = [note.route for note in notes]
    errors = [f"<routes>: no entry for {json.dumps(r)}" for r in routes if r not in listed]
    for route in dict.fromkeys(listed):
        name = json.dumps(route[:MAX_ROUTE_CHARS])
        if route not in routes:
            errors.append(f"<routes>: {name} is not one of the found routes")
        elif listed.count(route) > 1:
            errors.append(f"<routes>: {name} has more than one entry")
    status = {screen.id: screen.status for screen in spec.screens} if spec else {}
    for note in notes:
        where = f"<routes>: {json.dumps(note.route[:MAX_ROUTE_CHARS])}"
        if (note.screen is None) == (note.reason is None):
            errors.append(f"{where} needs either a screen or a reason, exactly one of the two")
        elif note.screen is not None and spec and status.get(note.screen) in (None, "new"):
            screen = one_line(note.screen)[:MAX_REASON]
            errors.append(f"{where}: {screen!r} is not an existing or changed screen of the spec")
    return notes, errors

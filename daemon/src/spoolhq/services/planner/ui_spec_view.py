"""What a UI spec says, for the user: one line, the draft banner's warning, and the whole
draft in parts for the app. Everything in it is untrusted text."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

from spoolhq.services.planner.model import PlannerError, one_line
from spoolhq.services.planner.ui_claims import (
    UI_SPEC_FILE,
    read_record,
    recorded_changes,
    repo_files,
    route_problems,
)
from spoolhq.services.planner.ui_present import UiWork, own_ids, own_part, read_work, with_edits
from spoolhq.services.planner.ui_spec import References, is_others, plural, reference_files
from spoolhq.services.projects import Project
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.uispec import (
    Problem,
    Screen,
    Status,
    UiSpec,
    check_references,
    check_sources,
    parse_ui_spec,
)

MAX_REASON = 200


def assumption_count(spec: UiSpec) -> int:
    """The lines under ``## Assumptions``, or its list items when it is a list."""
    text = next((s.text for s in spec.shared if s.name == "Assumptions"), "")
    lines = [line.rstrip() for line in text.split("\n")[1:] if line.strip()]
    lines = [line for line in lines if line.startswith(("- ", "* "))] or lines
    if len(lines) == 1 and lines[0].strip("-*. ").casefold() == "none":
        return 0
    return len(lines)


def _to_check(
    spec: UiSpec, found: References, changes: int, routes: int, work: UiWork | None
) -> list[str]:
    """The non-zero counts of what the user should look at."""
    images = [i for i in found.images if not is_others(i, work.feature if work else None)]
    unused = [p for p in check_references(spec, images) if p.code == "unused-image"]
    screens = own_part(spec, work).screens
    without = sum(not s.references for s in screens if s.status != "existing")
    feature = work is not None and work.screens is not None
    counts = [
        (without, f"{without} without an image"),
        (
            n := work.assumptions if work and feature else assumption_count(spec),
            plural(n, "assumption"),
        ),
        (len(unused), plural(len(unused), "unused image")),
        (len(found.skipped), plural(len(found.skipped), "skipped file")),
        (changes, f"{plural(changes, 'change')} since the last spec"),
        (routes, f"{plural(routes, 'route')} not found"),
    ]
    return [text for count, text in counts if count]


def _feature_line(spec: UiSpec, work: UiWork) -> str:
    """``UI spec: 1 screen changed, 1 new, 14 unchanged``, and the shell when it changes."""
    own = own_part(spec, work).screens
    by_status = Counter(screen.status for screen in own)
    counts = [
        (by_status["changed"], "changed"),
        (by_status["new"], "new"),
        (by_status["existing"], "written again"),
        (len(work.gone), "gone"),
        (len(spec.screens) - len(own), "unchanged"),
    ]
    (first, what), *rest = [found for found in counts if found[0]] or [(0, "changed")]
    parts = [f"{plural(first, 'screen')} {what}", *(f"{count} {word}" for count, word in rest)]
    if work.shell and spec.shell is not None:
        parts.append(f"shell {'written again' if spec.shell.status == 'existing' else 'changed'}")
    return f"UI spec: {', '.join(parts)}"


def describe_ui_spec(
    spec: UiSpec,
    found: References,
    changes: int = 0,
    routes: int = 0,
    work: UiWork | None = None,
) -> str:
    """``UI spec: 5 screens (4 existing, 1 new), 1 without an image, 3 assumptions`` or
    ``no UI: <reason>``. ``changes`` counts what changed since the last spec,
    ``routes`` the routes that weren't found. Of a feature's spec only its own part,
    ``work``, is counted."""
    if work is not None and work.screens is not None:
        first = _feature_line(spec, work)
    elif spec.no_ui is None:
        first = f"UI spec: {plural(len(spec.screens), 'screen')}"
        by_status = Counter(screen.status for screen in spec.screens)
        if by_status:
            counts = [f"{by_status[s]} {s}" for s in get_args(Status) if by_status[s]]
            first += f" ({', '.join(counts)})"
    else:
        reason = one_line(spec.no_ui)
        cut = reason[: MAX_REASON - 1] + "…" if len(reason) > MAX_REASON else reason
        first = f"no UI: {cut}"
    return ", ".join([first, *_to_check(spec, found, changes, routes, work)])


def ui_spec_warning(settings: Project, workspace: Path) -> list[PlanProblem]:
    """One warning when the draft, as it is now, has something the user should look at."""
    path = workspace / UI_SPEC_FILE
    if not settings.context.ui_spec:
        return []
    try:
        data = path.read_bytes()
        work = read_work(read_record(workspace))
        spec = parse_ui_spec(data.decode("utf-8"), reachable=own_ids(work)).spec
        if spec is None:
            return []
        work = with_edits(settings, work, spec)
        found = reference_files(settings)
        routes = len(route_problems(settings, own_part(spec, work), repo_files(settings)))
    except (OSError, UnicodeDecodeError, PlannerError):
        return []
    changes = len(recorded_changes(workspace, data))
    if not _to_check(spec, found, changes, routes, work):
        return []
    summary = describe_ui_spec(spec, found, changes, routes, work)
    return [PlanProblem("ui_spec", (), f"{summary}. Check {path}")]


@dataclass(frozen=True)
class UiSpecView:
    """The draft as it is now. Without a ``spec`` it has errors, and ``raw`` is its text."""

    path: Path
    summary: str | None
    spec: UiSpec | None
    raw: str | None
    problems: tuple[Problem, ...]
    """The errors only, sorted by line; next to a ``spec``, files it names that are gone."""


def without_heading(text: str) -> str:
    """A section's ``text`` without its ``##`` line."""
    return text.partition("\n")[2].strip()


def screen_text(screen: Screen) -> str:
    """The screen's text without its heading and fields, which end at the first blank line."""
    lines = screen.text.splitlines()
    end = next((n for n, line in enumerate(lines) if not line.strip()), len(lines))
    return "\n".join(lines[end:]).strip()


def read_ui_spec(settings: Project, workspace: Path) -> UiSpecView | None:
    """The project's ``UI.md`` in parts; None without one. Raises PlannerError when it, or
    what it is checked against, can't be read."""
    path = workspace / UI_SPEC_FILE
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PlannerError(f"cannot read {path}: {exc}") from exc
    text = data.decode("utf-8", "replace").replace("\r\n", "\n")  # saved on Windows
    if not text.strip():
        return None
    work = read_work(read_record(workspace))
    parsed = parse_ui_spec(text, reachable=own_ids(work))
    if parsed.spec is None:
        errors = tuple(p for p in parsed.problems if p.level == "error")
        return UiSpecView(path, None, None, text, errors)
    try:
        found, files = reference_files(settings), repo_files(settings)
    except OSError as exc:
        raise PlannerError(f"cannot check {path}: {exc}") from exc
    work = with_edits(settings, work, parsed.spec)
    routes = len(route_problems(settings, own_part(parsed.spec, work), files))
    problems = [
        *check_references(parsed.spec, found.images),
        *check_sources(parsed.spec, files.tracked),
    ]
    changes = len(recorded_changes(workspace, data))
    summary = describe_ui_spec(parsed.spec, found, changes, routes, work)
    errors = tuple(sorted((p for p in problems if p.level == "error"), key=lambda p: p.line))
    return UiSpecView(path, summary, parsed.spec, None, errors)

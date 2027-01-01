"""Which pages of the UI have to be there now, and the markers their check looks for (T109).

Both come from the committed UI spec on the default branch and the tickets, never from a
worktree. The gate itself is ``services/gates/ui_shell.py``. See ``docs/ui-spec.md#markers``.
"""

from pathlib import Path

from spoolhq.services.context import PageMarkers
from spoolhq.services.gates import NO_SPEC, DuePage, DueUi
from spoolhq.services.git import GitError
from spoolhq.services.planner import builds_screens, committed_spec
from spoolhq.services.projects import Project
from spoolhq.services.tickets import Ticket, list_tickets
from spoolhq.services.uispec import UiSpec


def _spec(project: Project) -> tuple[UiSpec | None, str]:
    """The UI spec, or why there is none."""
    if not project.context.ui_spec:
        return None, NO_SPEC
    try:
        spec, wrong = committed_spec(project)
    except GitError as exc:
        return None, f"the UI spec can't be read: {exc}"
    if spec is None and wrong:
        return None, f"the UI spec can't be used: {next(iter(wrong.values()))}"
    return (None, NO_SPEC) if spec is None or spec.no_ui is not None else (spec, "")


def due_ui(project: Project, projects_dir: Path, current: Ticket | None = None) -> DueUi:
    """The pages the smoke command is asked for, in the spec's order. ``current`` is the
    ticket the gates run for: its own work counts as done."""
    spec, nothing = _spec(project)
    if spec is None:
        return DueUi(nothing=nothing)
    tickets = list_tickets(project.name, projects_dir=projects_dir).tickets
    done = {t.id for t in tickets if t.meta.status == "done"}
    if current is not None:
        done.add(current.id)
    pages: list[DuePage] = []
    for screen in spec.screens:
        naming = {t.id for t in tickets if screen.id in t.meta.screens and builds_screens(t)}
        if screen.route is None or not (screen.status == "existing" or naming & done):
            continue
        complete = screen.status == "existing" or naming <= done
        pages.append(DuePage(screen.id, screen.route, complete))
    existed = spec.shell is not None and spec.shell.status != "new"
    built = any(t.meta.ui_shell and t.id in done for t in tickets)
    return DueUi(tuple(pages), shell_due=existed or built, shell_existed=existed)


def page_markers(project: Project, ticket: Ticket) -> PageMarkers | None:
    """What the ticket's agents are told about the markers; None when no page is ever checked:
    without a UI spec or a smoke command that runs."""
    if not project.commands.smoke or not project.gates.smoke.enabled:
        return None
    spec, _ = _spec(project)
    if spec is None:
        return None
    own = [screen for screen in spec.screens if screen.id in ticket.meta.screens]
    return PageMarkers(
        screens=tuple(screen.id for screen in own),
        with_parameter=tuple(s.id for s in own if s.route and "/:" in s.route),
        builds_shell=ticket.meta.ui_shell,
    )

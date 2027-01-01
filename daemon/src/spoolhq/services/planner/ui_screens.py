"""Which screens of the UI spec a single ticket may name.

While a draft plan made with a UI spec waits for approval, those of ``UI.md``, because a new
ticket is approved with that plan. Otherwise those of the committed spec on the default
branch, never of a worktree. Everything in both is untrusted text.
"""

from collections.abc import Iterable, Mapping
from pathlib import Path

from spoolhq.services.git import GitError
from spoolhq.services.planner.ui_commit import drafted_with_ui, read_draft_spec
from spoolhq.services.planner.ui_present import committed_spec
from spoolhq.services.projects import load_project, run_data_dir
from spoolhq.services.scheduler import NewTicket, UiScreens
from spoolhq.services.tickets import TicketMeta, list_tickets
from spoolhq.services.uispec import screen_file


def ui_screens(project: str, *, projects_dir: Path) -> UiScreens:
    """The screens a ticket may name now, whatever their status, or why there are none.
    Raises ProjectError and TicketError."""
    settings = load_project(project, projects_dir=projects_dir)
    if not settings.context.ui_spec:
        return UiScreens(code="off", reason="The UI spec is turned off in the project's settings")
    workspace = run_data_dir(project, projects_dir)
    tickets = list_tickets(project, projects_dir=projects_dir).tickets
    committed = drafted_with_ui(workspace, tickets) is None
    wrong: Mapping[str, str] = {}
    if committed:
        try:
            spec, wrong = committed_spec(settings)
            errors = list(wrong.values())
        except GitError as exc:
            spec, errors = None, [str(exc)]
    else:
        spec, errors = read_draft_spec(settings, workspace)
    if spec is None and errors:
        reason = f"The UI spec can't be read: {errors[0]}"
        return UiScreens(code="unreadable", reason=reason)
    if spec is None or spec.no_ui is not None:
        return UiScreens()
    usable = tuple(screen for screen in spec.screens if screen_file(screen.id) not in wrong)
    return UiScreens(usable, None, None, committed)


def screens_for(
    project: str, tickets: Iterable[NewTicket | TicketMeta], *, projects_dir: Path
) -> UiScreens:
    """``ui_screens`` to check ``tickets`` against; nothing is read when none of them names a
    screen or the app shell."""
    if any(ticket.screens or ticket.ui_shell for ticket in tickets):
        return ui_screens(project, projects_dir=projects_dir)
    return UiScreens()

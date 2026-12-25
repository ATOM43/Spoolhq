"""What one ticket gets of the approved UI spec: the shared sections and its own screens.

The one source for the run loop, ``spool prompt show`` and ``spool review``. It reads the
files from the default branch, never from a worktree, so no ticket can change what it is
built or reviewed against. See ``docs/ui-spec.md``.
"""

from pathlib import Path

from spoolhq.services.context import DependencyView, UiView
from spoolhq.services.git import GitError
from spoolhq.services.planner import committed_spec
from spoolhq.services.projects import Project
from spoolhq.services.tickets import Ticket, list_tickets
from spoolhq.services.uispec import SPEC_FILE, quote, screen_file, shared_text


def ticket_ui(
    project: Project, projects_dir: Path, ticket: Ticket
) -> tuple[UiView | None, tuple[str, ...]]:
    """The ticket's part of the UI spec, None without one, and a line for each part that
    should be there and isn't. Never a reason to stop a run."""
    wanted = ticket.meta.screens
    if not project.context.ui_spec or not (wanted or ticket.meta.ui_shell):
        return None, ()
    branch = project.default_branch
    try:
        spec, wrong = committed_spec(project)
    except GitError as exc:
        return None, (f"the UI spec on {branch} can't be read: {exc}",)
    if spec is None:
        return None, tuple(f"the UI spec on {branch} can't be used: {w}" for w in wrong.values())
    known = {screen.id: screen.text for screen in spec.screens}
    missing = [
        f"{screen_file(i)} on {branch} can't be used: {wrong[screen_file(i)]}"
        if i in known and screen_file(i) in wrong
        else f"the UI spec on {branch} has no screen {quote(i)}"
        for i in wanted
        if i not in known or screen_file(i) in wrong
    ]
    view = UiView(
        shared=shared_text(spec),
        screens=tuple(
            (screen_file(i), text)
            for i, text in known.items()
            if i in wanted and screen_file(i) not in wrong
        ),
        others=tuple(
            DependencyView(t.id, t.meta.title, t.meta.status)
            for t in list_tickets(project.name, projects_dir=projects_dir).tickets
            if t.id != ticket.id and t.meta.status != "done" and {*t.meta.screens} & {*wanted}
        ),
        files=frozenset({SPEC_FILE, *map(screen_file, known)}),
    )
    return view, tuple(missing)

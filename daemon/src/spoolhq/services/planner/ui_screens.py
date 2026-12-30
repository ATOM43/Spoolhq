"""Which screens of the UI spec a single ticket may name.

While a draft plan made with a UI spec waits for approval, those of ``UI.md``, because a new
ticket is approved with that plan. Otherwise those of the committed spec on the default
branch, never of a worktree. Everything in both is untrusted text.
"""

from collections.abc import Iterable
from pathlib import Path

from spoolhq.services.git import GitError, branch_sha
from spoolhq.services.planner.ui_commit import committed_ui, drafted_with_ui, read_draft_spec
from spoolhq.services.projects import Project, load_project, run_data_dir
from spoolhq.services.scheduler import NewTicket, UiScreens
from spoolhq.services.tickets import TicketMeta, list_tickets
from spoolhq.services.uispec import (
    SPEC_FILE,
    UiSpec,
    is_ours,
    join_spec,
    parse_ui_spec,
    screen_file,
)

# Stands in for a screen whose file can't be used, so that the others can still be read.
_STUB = "## Screen: {}\nroute: none\nstatus: existing\nsource: x\nreference: none\n"


def _read(files: dict[str, str]) -> tuple[UiSpec | None, dict[str, str]]:
    """The spec in ``files``, and what is wrong with it by file; None when that is more than
    single screens."""
    wrong: dict[str, str] = {}
    while True:
        found: dict[str, str] = {}
        try:
            parsed = parse_ui_spec(join_spec(files))
        except KeyError as exc:
            found[str(exc.args[0])] = "it is missing"
        else:
            if parsed.spec is not None:
                return parsed.spec, wrong
            errors = [problem for problem in parsed.problems if problem.level == "error"]
            for problem in errors:
                # The line is the joined text's, so it isn't shown.
                why = problem.message.removeprefix(f"{problem.section}, line {problem.line}: ")
                name = problem.section.removeprefix("screen ").strip("'")
                if screen_file(name) in files.keys() - wrong.keys():
                    found.setdefault(screen_file(name), why)
            if not found:
                return None, {SPEC_FILE: errors[0].message}
        wrong |= found
        files = files | {path: _STUB.format(Path(path).stem) for path in found}


def committed_spec(settings: Project) -> tuple[UiSpec | None, dict[str, str]]:
    """The spec on the default branch, and what is wrong with it by file. A screen whose file
    is wrong is only a stub in it. No spec and nothing wrong: there is none. Raises GitError."""
    sha = branch_sha(settings.repo_path, settings.default_branch)
    there = committed_ui(settings.repo_path, sha) if sha else {}
    files = {path: text for path, text in there.items() if text is not None and is_ours(text)}
    return _read(files) if SPEC_FILE in files else (None, {})


def ui_screens(project: str, *, projects_dir: Path) -> UiScreens:
    """The screens a ticket may name now, whatever their status, or why there are none.
    Raises ProjectError and TicketError."""
    settings = load_project(project, projects_dir=projects_dir)
    if not settings.context.ui_spec:
        return UiScreens(code="off", reason="The UI spec is turned off in the project's settings")
    workspace = run_data_dir(project, projects_dir)
    tickets = list_tickets(project, projects_dir=projects_dir).tickets
    committed = drafted_with_ui(workspace, tickets) is None
    wrong: dict[str, str] = {}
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

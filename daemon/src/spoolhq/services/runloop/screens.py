"""What one ticket gets of the approved UI spec: the shared sections and its own screens.

The one source for the run loop, ``spool prompt show`` and ``spool review``. It reads the
files from the default branch, never from a worktree, so no ticket can change what it is
built or reviewed against. See ``docs/ui-spec.md``.
"""

from pathlib import Path

from spoolhq.services.context import DependencyView, UiView
from spoolhq.services.git import GitError, branch_sha
from spoolhq.services.planner import committed_ui
from spoolhq.services.projects import Project
from spoolhq.services.tickets import Ticket, list_tickets
from spoolhq.services.uispec import (
    SPEC_FILE,
    UiSpec,
    is_ours,
    join_spec,
    parse_ui_spec,
    quote,
    screen_file,
    shared_text,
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
        sha = branch_sha(project.repo_path, branch)
        there = committed_ui(project.repo_path, sha) if sha else {}
    except GitError as exc:
        return None, (f"the UI spec on {branch} can't be read: {exc}",)
    files = {path: text for path, text in there.items() if text is not None and is_ours(text)}
    if SPEC_FILE not in files:
        return None, ()
    spec, wrong = _read(files)
    if spec is None:
        return None, (f"the UI spec on {branch} can't be used: {wrong[SPEC_FILE]}",)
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

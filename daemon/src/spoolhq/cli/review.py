"""`spool review`: run the reviewer agent on a ticket's committed work.

It builds the inputs from the ticket store and `git diff <base>...HEAD` in the folder,
and runs the real reviewer. No gates run here: items naming a configured command are
reported as not yet checked, and the reviewer judges them from the code.
"""

import threading
from pathlib import Path
from typing import Annotated

import typer

from spoolhq.cli.common import fail, settings
from spoolhq.cli.runs import _run_log
from spoolhq.core.config import home_dir
from spoolhq.services.agents import AgentRunner, BackendUnavailableError
from spoolhq.services.gates import GateRun, gate_checked
from spoolhq.services.git import (
    CommitFiles,
    DirtyRepoError,
    GitError,
    changed_paths,
    ensure_clean,
    is_work_tree,
    run_git,
)
from spoolhq.services.notes import notes_home
from spoolhq.services.projects import (
    Project,
    ProjectError,
    open_plan,
    run_data_dir,
    settings_to_run,
    spec_text,
)
from spoolhq.services.review import (
    ItemVerdict,
    ProductProblem,
    ReviewInputs,
    ReviewResult,
    plan_problem,
    review,
)
from spoolhq.services.runloop import (
    as_judged,
    folder_code_map,
    off_limits,
    page_markers,
    product_view,
    review_cases,
    ticket_ui,
)
from spoolhq.services.tickets import (
    Ticket,
    TicketError,
    TicketValidationError,
    brief_text,
    load_ticket,
)

PROMPTS_DIR = "prompts"
MARKS = {"met": "✓", "not_met": "✗", "not_checked": "? not checked"}


def make_runner(project: Project) -> AgentRunner:
    """The project's ``agents.reviewer`` backend; tests replace it with a fake."""
    return project.agents.runner_for("reviewer")


def _item(item: ItemVerdict) -> str:
    line = f"{MARKS[item.result]} {item.index}. {item.item}"
    if item.result != "met" or item.source == "gates":  # say which gate stands
        line += f" — {item.downgraded or item.reason}"
    where = ", ".join(f"{e.file}:{e.location}" for e in item.evidence)
    return f"{line} [{where}]" if where else line


def _problem(p: ProductProblem) -> str:
    mark = "✗ sent back" if p.sent_back else f"→ left for {p.covered_by}"
    if p.follow_up:
        mark = "→ follow-up"
    if p.replaces_decision is not None:
        mark = f"→ replaces decision {p.replaces_decision:03d}"
    places = f"{p.file}:{p.location} and {p.against.file}:{p.against.location}"
    when = f" When: {p.when}" if p.when else ""
    return f"{mark}: {p.kind} [{places}] — {p.problem}{when} Fix: {p.fix}"


def describe(result: ReviewResult) -> list[str]:
    """Each item with its result and evidence, the scope findings, the product
    problems, then the computed verdict with its rule, and what was ignored in the answer."""
    lines = [_item(item) for item in result.items]
    lines += [f"✗ outside the scope: {f.file} — {f.reason}" for f in result.scope_findings]
    lines += [_problem(p) for p in result.product_problems]
    lines.append(f"verdict: {result.verdict} ({result.rule})")
    lines += [f"ignored: {line}" for line in result.ignored]
    if result.summary:
        lines.append(result.summary)
    return lines


def _judged(ticket: Ticket, project: Project, workspace: Path, folder: Path) -> Ticket:
    """``ticket`` in the words the run loop judges it by, its latest run's resolutions
    included. A ticket back at ``ready`` has none: its last run was thrown away."""
    with _run_log(workspace) as run_log:
        runs = run_log.list_runs(ticket_id=ticket.id, limit=1) if run_log else []
        live = runs and ticket.meta.status not in ("draft", "ready")
        return as_judged(ticket, project, folder, run_log, runs[0].id if live else None)


def review_command(
    project: Annotated[str, typer.Argument(help="Project name.")],
    ticket_id: Annotated[str, typer.Argument(metavar="TICKET", help="Ticket id, like T04.")],
    path: Annotated[
        Path | None,
        typer.Option(help="Folder with the committed work (default: the project's repository)."),
    ] = None,
    base: Annotated[
        str | None,
        typer.Option(help="Ref to diff against (default: the project's default branch)."),
    ] = None,
) -> None:
    """Review a ticket's committed work; exit 0 approved, 1 changes or human, 2 not finished."""
    projects_dir = settings().projects_dir
    try:
        project_settings = settings_to_run(project, projects_dir=projects_dir)
        ticket = load_ticket(project, ticket_id, projects_dir=projects_dir)
    except TicketValidationError as exc:
        fail("error: " + "; ".join(exc.errors))
    except (ProjectError, TicketError) as exc:
        fail(f"error: {exc}")
    folder = (path if path is not None else project_settings.repo_path).resolve()
    if not is_work_tree(folder):
        fail(f"error: not a git repository: {folder}")
    try:
        ensure_clean(folder)
        change = f"{base or project_settings.default_branch}...HEAD"
        diff_text = run_git(["diff", change], folder).check().stdout
        changed_files = changed_paths(folder, change)
        start = run_git(["merge-base", base or project_settings.default_branch, "HEAD"], folder)
        home = notes_home(CommitFiles(folder, base or project_settings.default_branch))
    except (DirtyRepoError, GitError) as exc:
        fail(f"error: {exc}")

    ticket = _judged(ticket, project_settings, run_data_dir(project, projects_dir), folder)
    done_when = tuple(item.text for item in ticket.done_when)
    commands = project_settings.commands.model_dump()
    # Without a gate run, every item a gate checks is unchecked; which items are the
    # reviewer's anyway (declined, or their cases withdrawn) is decided as in a run.
    items = [(item.text, item.check) for item in ticket.done_when]
    found = review_cases(folder, project_settings, ticket)
    gated = gate_checked(items, commands, GateRun(()), *found)
    for index in gated:
        typer.echo(f"not yet checked by the gates: {index}. {done_when[index - 1]}", err=True)
    ui, missing = ticket_ui(project_settings, projects_dir, ticket)
    for line in missing:
        typer.echo(line, err=True)
    start_sha = start.check().stdout.strip()
    inputs = ReviewInputs(
        ticket_id=ticket.id,
        title=ticket.meta.title,
        body=ticket.body,
        done_when=done_when,
        gate_checked={},
        diff=diff_text,
        changed_files=changed_files,
        gate_summary=(),
        worktree=folder,
        notes_home=home,
        spec=spec_text(project, projects_dir=projects_dir),
        feature=brief_text(open_plan(project, projects_dir=projects_dir), ticket.meta.feature),
        ui=ui,
        markers=page_markers(project_settings, ticket),
        test_paths=tuple(project_settings.gates.test_paths),
        off_limits=off_limits(CommitFiles(folder, start_sha), project_settings, home),
        product=product_view(
            project_settings,
            projects_dir,
            folder,
            base=start_sha,
            changed=changed_files,
            home=home,
            code_map=folder_code_map(
                project_settings,
                run_data_dir(project, projects_dir),
                home_dir(),
                say=lambda line: typer.echo(line, err=True),
                folder=folder,
            ),
        ),
    )
    try:
        result = review(
            inputs,
            make_runner(project_settings),
            home=home_dir(),
            override_dir=run_data_dir(project, projects_dir) / PROMPTS_DIR,
            cancel=threading.Event(),
        )
    except (ValueError, BackendUnavailableError) as exc:  # PolicyError is a ValueError
        fail(f"error: {exc}")

    if result.verdict is None:
        typer.echo(f"review did not finish: {result.run_outcome}", err=True)
        if result.summary:
            typer.echo(result.summary, err=True)
        raise typer.Exit(code=2)
    for line in describe(result):
        typer.echo(line)
    # An item a gate will check isn't the plan's fault.
    if problem := plan_problem([item for item in result.items if item.index not in gated]):
        typer.echo(problem, err=True)
    if result.verdict != "approved":
        raise typer.Exit(code=1)

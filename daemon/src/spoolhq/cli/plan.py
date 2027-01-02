"""`spool plan`: generate a plan from the spec, show and approve it, check it, show the
next ticket and the progress figures.

These call the planner and scheduler services directly; the daemon is not needed.
`generate` runs the planner agent here, like `spool review`, and so does `approve` to
write the approved tickets' acceptance cases, as approval in the app does.
"""

import threading
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from spoolhq.cli.common import fail, hours, settings, table
from spoolhq.core.config import home_dir
from spoolhq.core.ids import brief_kind
from spoolhq.services.agents import AgentRunner, BackendUnavailableError
from spoolhq.services.agents.endpoint import RefusedRunner
from spoolhq.services.endpoints.resolve import role_problem
from spoolhq.services.notes import FolderFiles, notes_home
from spoolhq.services.planner import (
    PlannerError,
    PlanResult,
    approve_plan,
    brief_problems,
    check_problems,
    check_ui,
    declared_gates,
    draft_warnings,
    feature_task,
    generate_plan,
    load_existing,
    one_line,
    plan_overview,
    unvalidated_warning,
    waiting_stack,
)
from spoolhq.services.projects import (
    ProjectError,
    check_plannable,
    load_project,
    run_data_dir,
    settings_to_run,
)
from spoolhq.services.runloop import author_plan, cases_to_write, ensure_ui_spec
from spoolhq.services.scheduler import (
    WHAT_TO_DO,
    PlanError,
    critical_path,
    explain_idle,
    next_ready,
    summary,
    validate_plan,
)
from spoolhq.services.stack import ensure_stack
from spoolhq.services.tickets import (
    InvalidTicket,
    TicketError,
    TicketListing,
    TicketMeta,
    list_tickets,
)

plan_app = typer.Typer(
    name="plan",
    help="Generate, review and approve a project's plan; see what runs next.",
    no_args_is_help=True,
)

ProjectArg = Annotated[str, typer.Argument(help="Project name.")]

ARROW = " → "


def _listing(project: str) -> TicketListing:
    try:
        return list_tickets(project, projects_dir=settings().projects_dir)
    except TicketError as exc:
        fail(f"error: {exc}")


def _invalid_lines(invalid: list[InvalidTicket]) -> list[str]:
    lines = [f"Invalid ticket files ({len(invalid)}):"]
    lines += [f"  {error}" for ticket in invalid for error in ticket.errors]
    return lines


def _valid_listing(project: str) -> TicketListing:
    """The project's tickets; exits with the errors if a file or the plan is invalid."""
    listing = _listing(project)
    if listing.invalid:
        fail("\n".join([*_invalid_lines(listing.invalid), "Fix them first (spool plan check)."]))
    return listing


def _plan_failed(exc: PlanError) -> NoReturn:
    fail(f"error: {exc}")


@plan_app.command("check")
def check_command(project: ProjectArg) -> None:
    """Check the whole plan: dependencies, cycles, duplicate ids and invalid files."""
    listing = _listing(project)
    problems = validate_plan(listing.tickets)
    lines: list[str] = []
    if problems:
        lines.append(f"Plan problems ({len(problems)}):")
        lines += [f"  {problem.message}" for problem in problems]
    if listing.invalid:
        if lines:
            lines.append("")
        lines += _invalid_lines(listing.invalid)
    if lines:
        for line in lines:
            typer.echo(line)
        raise typer.Exit(code=1)
    count = len(listing.tickets)
    typer.echo(f"plan is valid ({count} ticket{'' if count == 1 else 's'})")


@plan_app.command("next")
def next_command(project: ProjectArg) -> None:
    """Show the ticket that runs next, or why none can."""
    tickets = _valid_listing(project).tickets
    try:
        ticket = next_ready(tickets)
        reason = explain_idle(tickets)
    except PlanError as exc:
        _plan_failed(exc)
    if ticket is not None:
        typer.echo(f"{ticket.id} · {ticket.meta.title}")
    elif reason is not None:
        typer.echo(f"nothing to run: {reason.message}")


@plan_app.command("summary")
def summary_command(project: ProjectArg) -> None:
    """Tickets per status, the hours left and the critical path."""
    tickets = _valid_listing(project).tickets
    try:
        figures = summary(tickets)
    except PlanError as exc:
        _plan_failed(exc)
    width = max(len(status) for status in figures.counts) + 1
    for status, count in figures.counts.items():
        typer.echo(f"{status + ':':<{width}} {count}")
    typer.echo("")
    typer.echo(f"remaining:     {hours(figures.remaining_hours)}")
    path = figures.critical_path
    if path.ticket_ids:
        chain = ARROW.join(path.ticket_ids)
        typer.echo(f"critical path: {chain} ({hours(path.hours)})")
    else:
        typer.echo("critical path: none")


# generate, show, approve ------------------------------------------------------------------


def _setup_lines(project: str, verb: str) -> list[str]:
    """What the draft plan sets the project up with, and the ticket that does it."""
    projects_dir = settings().projects_dir
    loaded = load_project(project, projects_dir=projects_dir)
    waiting = waiting_stack(loaded, run_data_dir(project, projects_dir))
    if waiting is None or waiting.setup is None or waiting.stack.choice.stack is None:
        return []
    new = waiting.stack.choice.stack
    return [
        f"{'existing code' if waiting.stack.choice.code else 'new stack'}: {new.summary}",
        f"  {waiting.stack.choice.reason}",
        f"{verb} these packages for the setup ticket {waiting.setup}:"
        if waiting.stack.choice.code
        else f"{verb} these dependencies for the setup ticket {waiting.setup}:",
        *(f"  {line}" for line in new.listed()),
    ]


def make_runner(project: str) -> AgentRunner:
    """The project's ``agents.planner`` backend, or one that only says why it can't run;
    tests replace it with a fake."""
    try:
        settings_ = settings_to_run(project, projects_dir=settings().projects_dir)
    except ProjectError as exc:
        fail(f"error: {exc}")
    agents = settings_.agents
    if problem := role_problem(agents, "planner", home_dir()):
        return RefusedRunner(agents.backend_for("planner"), problem)
    return agents.runner_for("planner")


def _problem_lines(project: str, listing: TicketListing) -> list[str]:
    """The plan's problems, then, unindented, a note on items with no check and one for each
    warning about the UI and from ``draft_warnings``, then what the plan leaves out."""
    projects_dir = settings().projects_dir
    try:
        loaded = load_project(project, projects_dir=projects_dir)
        if waiting := waiting_stack(loaded, run_data_dir(project, projects_dir)):
            loaded = waiting.stack.settings
    except ProjectError as exc:
        fail(f"error: {exc}")
    gates, home = declared_gates(loaded), notes_home(FolderFiles(loaded.repo_path))
    problems = [problem.message for problem in validate_plan(listing.tickets)]
    problems += [error for ticket in listing.invalid for error in ticket.errors]
    problems += [problem.message for problem in check_problems(listing.tickets, gates, home)]
    if waiting is not None and waiting.problem:
        problems.append(waiting.problem)
    workspace = run_data_dir(project, projects_dir)
    ui = check_ui(loaded, workspace, listing.tickets)
    problems += [problem.message for problem in ui.problems]
    problems += [problem.message for problem in brief_problems(listing.tickets, workspace)]
    warnings = (
        *unvalidated_warning(listing.tickets),
        *ui.warnings,
        *draft_warnings(
            listing.tickets,
            workspace,
            waiting.setup if waiting else None,
            loaded.commands,
            loaded.context.max_ticket_lines,
        ),
    )
    notes = [f"note: {warning.message}" for warning in warnings]
    return ([f"  {problem}" for problem in problems] or ["  none"]) + notes + _left_out(project)


UNDERSTOOD = {"assumed": "Assumed", "stated": "Stated in the task"}


def _understood(project: str) -> list[str]:
    """How the planner read the task, its own assumptions first."""
    plan = plan_overview(project, projects_dir=settings().projects_dir)
    found = plan.understood
    if not found:
        return []
    lines = ["What the planner understood:"]
    for kind, label in UNDERSTOOD.items():
        entries = [e for e in found if e.kind == kind]
        lines += [f"  {label}:"] if entries else []
        for entry in entries:
            about = "; ".join(f"{part}: {text}" for part, text in entry.parts.items())
            lines.append(f"    {entry.text} ({about})")
    again = "Correct the task and run: spool plan generate"
    if plan.feature:
        command = f"spool {brief_kind(plan.feature)} plan"
        again = f"Correct the brief of {plan.feature} and run: {command}"
    target = f"{project} {plan.feature}" if plan.feature else project
    return [*lines, f"  Something wrong? {again} {target}"]


WHY_NOT_BUILT = {"person": "only a person can do it", "out_of_scope": "out of scope"}


def _left_out(project: str) -> list[str]:
    """The parts of the task that the plan doesn't build, then the missing files."""
    parts = plan_overview(project, projects_dir=settings().projects_dir).not_built
    lines = [f"  {p.part} ({WHY_NOT_BUILT.get(p.why, p.why)}): {p.text}: {p.note}" for p in parts]
    return (["Not built by this plan:", *lines] if parts else []) + _missing(project)


def _missing(project: str) -> list[str]:
    """The files the drafts need that aren't in the repository, and what to do."""
    found = plan_overview(project, projects_dir=settings().projects_dir).missing_inputs
    if not found:
        return []
    lines = [f"  {problem} for {', '.join(problem.ticket_ids)}" for problem in found]
    return ["files that aren't ready:", *lines, f"  {WHAT_TO_DO}, then check again"]


def _path_line(listing: TicketListing) -> str:
    if validate_plan(listing.tickets) or listing.invalid:
        return "critical path: unknown (the plan has problems)"
    path = critical_path(listing.tickets)
    if not path.ticket_ids:
        return "critical path: none"
    return f"critical path: {ARROW.join(path.ticket_ids)} ({hours(path.hours)})"


def describe_plan(project: str, result: PlanResult, listing: TicketListing) -> list[str]:
    """Count, hours, kept and deleted tickets, the critical path and the problems."""
    written = set(result.written)
    total = sum(t.meta.estimate_h for t in listing.tickets if t.id in written)
    count = len(written)
    lines = [f"wrote {count} draft ticket{'' if count == 1 else 's'} ({hours(total)})"]
    if result.kept:
        lines.append(f"kept: {', '.join(result.kept)}")
    if result.deleted:
        lines.append(f"deleted: {', '.join(result.deleted)}")
    lines += [*result.fixed, *result.renumbered]
    if result.rejected:
        lines.append(f"{len(result.rejected)} items still fail the check rules after a re-ask;")
        lines.append("fix them in the ticket files before approving (listed under problems)")
    lines += [
        _path_line(listing),
        *_understood(project),
        "problems:",
        *_problem_lines(project, listing),
    ]
    return lines


@plan_app.command("generate")
def generate_command(
    project: ProjectArg,
    template_description: Annotated[
        Path | None,
        typer.Option(
            exists=True, dir_okay=False, help="File describing the stack template applied."
        ),
    ] = None,
) -> None:
    """Run the planner on the project's CONTEXT.md and write draft tickets. A design run
    writes the UI spec (UI.md) first, unless context.ui_spec is false. In a project with
    no code and no commands, a template or a new stack is chosen before that; approving
    applies it. In a project with code and no test command, the first ticket adds what lint
    and the tests need."""
    description = None
    if template_description is not None:
        try:
            description = template_description.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            fail(f"error: cannot read {template_description}: {exc}")
    generate(project, description)


def generate(project: str, description: str | None = None, feature: str | None = None) -> None:
    """Plan the whole product, or one feature, and show the steps and the result."""
    projects_dir = settings().projects_dir
    try:
        if feature is None:
            check_plannable(project, projects_dir=projects_dir)
        else:
            settings_to_run(project, projects_dir=projects_dir)
            feature_task(project, feature, projects_dir=projects_dir)
        load_existing(project, projects_dir=projects_dir, feature=feature)
    except (PlannerError, ProjectError) as exc:
        fail(f"error: {exc}")
    typer.echo("planning… (this can take a few minutes)", err=True)
    runner = make_runner(project)
    try:
        loaded, stack = settings_to_run(project, projects_dir=projects_dir), None
        if loaded.commands.test is None:
            chosen = ensure_stack(
                loaded,
                runner,
                projects_dir=projects_dir,
                home=home_dir(),
                cancel=threading.Event(),
            )
            if (stack := chosen.stack) is None:
                fail(f"error: {chosen.error}")
            typer.echo(stack.title)
            typer.echo(f"  {stack.choice.reason}")
        step = ensure_ui_spec(
            loaded,
            runner,
            projects_dir=projects_dir,
            home=home_dir(),
            template_description=description,
            cancel=threading.Event(),
            report=lambda line: typer.echo(line, err=True),
            stack=stack,
            feature=feature,
        )
        if step.error is not None:
            fail(f"error: {step.error}")
        if step.summary is not None:
            typer.echo(step.summary)
            if step.path is not None:
                typer.echo(f"  {step.path}")
        for note in step.notes:
            typer.echo(f"note: {note}")
        result = generate_plan(
            project,
            runner,
            projects_dir=projects_dir,
            home=home_dir(),
            template_description=description,
            cancel=threading.Event(),
            ui_spec=step.text,
            ui_work=step.work,
            stack=stack,
            feature=feature,
        )
    except (PlannerError, ProjectError, BackendUnavailableError) as exc:
        fail(f"error: {exc}")
    if result.error is not None:
        fail(f"error: {result.error}")
    for line in describe_plan(project, result, _listing(project)):
        typer.echo(line)
    for line in _setup_lines(project, "approving also approves"):
        typer.echo(line)
    typer.echo(f"review the drafts (spool plan show {project}), then: spool plan approve {project}")


def _screens(meta: TicketMeta) -> str:
    """The ticket's screens (untrusted), after ``app shell`` when it builds that."""
    parts = [*(["app shell"] if meta.ui_shell else []), *map(one_line, meta.screens)]
    return ", ".join(parts) or "-"


@plan_app.command("show")
def show_command(project: ProjectArg) -> None:
    """List the draft tickets with their dependencies and estimates, and the problems."""
    listing = _listing(project)
    drafts = [ticket for ticket in listing.tickets if ticket.meta.status == "draft"]
    if drafts:
        # Only a plan with a UI has the column.
        ui = any(t.meta.screens or t.meta.ui_shell for t in drafts)
        rows = [("ID", "ESTIMATE", "DEPENDS ON", *(("SCREENS",) if ui else ()), "TITLE")]
        rows += [
            (
                t.id,
                hours(t.meta.estimate_h),
                ", ".join(t.meta.depends_on) or "-",
                *((_screens(t.meta),) if ui else ()),
                t.meta.title,
            )
            for t in drafts
        ]
        for line in table(rows):
            typer.echo(line)
        total = sum(t.meta.estimate_h for t in drafts)
        named = ", ".join(sorted({t.meta.feature for t in drafts if t.meta.feature}))
        typer.echo(f"\n{len(drafts)} drafts{f' for {named}' if named else ''}, {hours(total)}")
    else:
        typer.echo("no draft tickets")
    for line in [*_understood(project), "problems:", *_problem_lines(project, listing)]:
        typer.echo(line)


@plan_app.command("approve")
def approve_command(
    project: ProjectArg,
    yes: Annotated[
        bool, typer.Option("--yes", help="Don't ask when files the tickets need are missing.")
    ] = False,
) -> None:
    """Check the whole plan, commit its UI spec and new reference images, put the template
    it was made for into the repository, move every draft to ready, then write and commit
    the approved tickets' acceptance cases (the planner's backend, as approval in the app
    does)."""
    projects_dir = settings().projects_dir
    try:
        loaded = load_project(project, projects_dir=projects_dir)
        waiting = waiting_stack(loaded, run_data_dir(project, projects_dir))
        if missing := _missing(project):
            typer.echo("\n".join(missing), err=True)
            typer.echo("A ticket whose files are missing won't start.", err=True)
            if not yes and not typer.confirm("Approve the plan all the same?"):
                fail("not approved")
        setup_lines = _setup_lines(project, "approved")
        approved = approve_plan(project, projects_dir=projects_dir, report=typer.echo)
    except (PlannerError, ProjectError) as exc:
        fail(f"error: {exc}")
    if waiting is not None:
        commands = waiting.stack.settings.commands.model_dump(exclude_none=True)
        if waiting.stack.choice.template is not None:
            typer.echo(f"put {waiting.stack.choice.template} into the repository")
        for line in setup_lines:
            typer.echo(line)
        typer.echo(f"set in project.yaml: {', '.join(commands)}")
    typer.echo(f"approved {len(approved)} tickets: {', '.join(approved)}")
    tickets = cases_to_write(project, approved, projects_dir=projects_dir)
    if not tickets:
        return
    try:
        confirmed = settings_to_run(project, projects_dir=projects_dir)
    except ProjectError as exc:
        typer.echo(f"no acceptance cases yet; each ticket writes its own: {exc}", err=True)
        return
    typer.echo(f"writing acceptance cases for {len(tickets)} tickets…", err=True)
    done = author_plan(
        confirmed,
        run_data_dir(project, projects_dir),
        tickets,
        make_runner(project),
        home_dir(),
        cancel=threading.Event(),
        report=typer.echo,
    )
    typer.echo(done.summary(len(tickets)))

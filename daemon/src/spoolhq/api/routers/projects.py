"""Project endpoints: list, read and create projects (``spool init``), edit
``project.yaml`` and ``CONTEXT.md`` with ETags (token required)."""

import sqlite3
from contextlib import suppress
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, Response, Security, status

from spoolhq.api.agents_problem import AgentsProblems
from spoolhq.api.errors import ApiError, edit_conflict, service_errors
from spoolhq.api.params import (
    IfMatch,
    ProjectName,
    require_if_match,
    run_log,
    settings,
    workspace,
)
from spoolhq.api.schemas.projects import (
    Confirm,
    Confirmation,
    ConfirmChange,
    ContextBrief,
    CreateProject,
    IdleView,
    JobStarted,
    PlanState,
    ProjectDetail,
    ProjectSummary,
    SettingsFile,
    SettingsProblem,
    SpecFile,
    UsageTotal,
    WaitingCommands,
)
from spoolhq.api.schemas.runs import RunView
from spoolhq.api.security import bearer_scheme
from spoolhq.services.creation import CreationError, CreationJobs
from spoolhq.services.endpoints.resolve import needs_model
from spoolhq.services.planner import is_first_plan
from spoolhq.services.projects import (
    EditConflict,
    PlanMoved,
    Project,
    ProjectError,
    ProjectValidationError,
    confirm,
    context_status,
    etag_of,
    has_spec,
    list_workspaces,
    load_project,
    parse_project,
    plan_in,
    save_project,
    save_spec,
    split_error,
    unconfirmed,
    write_if_match,
)
from spoolhq.services.projects.commands_check import failed_checks
from spoolhq.services.projects.open_move import DamagedMove, Place, read_move
from spoolhq.services.projects.stayed import forget_stayed, why_stayed
from spoolhq.services.runloop import RunLoop, RunLoopError, go_on, tags_problem
from spoolhq.services.runs import (
    RunLogError,
    RunRegistry,
    latest_phase,
    project_totals,
    queued_unblocks,
)
from spoolhq.services.scheduler import PlanError, all_ready, explain_idle, remaining_hours
from spoolhq.services.stack import (
    can_choose,
    no_commands_reason,
    read_setup,
    setup_refusal,
    waiting_commands,
)
from spoolhq.services.tickets import (
    DamagedState,
    Ticket,
    TicketError,
    TicketListing,
    list_tickets,
)

router = APIRouter(prefix="/api/projects", dependencies=[Security(bearer_scheme)])
NEEDS_YOU = ("awaiting_approval", "blocked")
COMMANDS_IN_USE = "A run is using the commands. Change them when it is finished"


def _load(
    folder: Path, name: str, request: Request
) -> tuple[Project | None, SettingsProblem | None]:
    """The project's settings, or the first problem of its ``project.yaml``."""
    try:
        project = load_project(name, projects_dir=settings(request).projects_dir)
        read_move(folder)  # nothing of the project runs while it is damaged
        return project, None
    except DamagedMove as exc:
        return None, SettingsProblem(file=str(exc.path), field=None, message=str(exc))
    except ProjectValidationError as exc:
        line = exc.errors[0]
        field, message = split_error(line)
    except ProjectError as exc:
        line = str(exc)
        field, message = None, line.removeprefix("project.yaml: ")  # the app adds it
    return None, SettingsProblem(file=plan_in(folder).place_of(line), field=field, message=message)


def _creating(request: Request, name: str) -> ProjectSummary | None:
    """A project a creation job still holds: reported as such, its files left alone."""
    jobs: CreationJobs = request.app.state.creation
    job_id = jobs.running(name)
    if job_id is None:
        return None
    return ProjectSummary(
        name=name, done=0, total=0, run_state="creating", needs_you=0, job_id=job_id
    )


def _summary(request: Request, name: str) -> tuple[ProjectSummary, TicketListing, Project | None]:
    folder = workspace(request, name)
    # Read first: an event written while the rest is read is then replayed after it.
    try:
        log = run_log(request, name)
        latest_seq = log.last_event_id()
        totals = project_totals(log)
    except (RunLogError, sqlite3.Error):
        log, latest_seq, totals = None, 0, None
    project, problem = _load(folder, name, request)
    with service_errors():
        try:
            listing = list_tickets(name, projects_dir=settings(request).projects_dir)
        except TicketError as exc:
            if not plan_in(folder).in_repository:
                raise
            # The plan or its state can't be read: this project says so, others still load.
            listing = TicketListing(tickets=[], invalid=[])
            if problem is None:
                line = str(exc)
                damaged = exc.path if isinstance(exc, DamagedState) else None
                file = str(damaged or plan_in(folder).place_of(line))
                problem = SettingsProblem(file=file, field=None, message=line)
            project = None
    statuses = [ticket.meta.status for ticket in listing.tickets]
    run, step, run_state = None, None, "idle"
    if project is not None:
        loop: RunLoop = request.app.state.runloop
        try:
            current = loop.current(name)
        except RunLoopError:
            current = None
        if current is not None and current.run is not None:
            run = RunView.of(current.run)
            step = latest_phase(log, current.run.id) if log is not None else None
            run_state = current.run.status.value if current.active else "idle"
    try:
        remaining = remaining_hours(listing.tickets)
    except PlanError:
        remaining = 0.0
    cost = totals.cost_micro_usd if totals else None
    summary = ProjectSummary(
        name=name,
        done=statuses.count("done"),
        total=len(statuses),
        run_state=run_state,
        needs_you=sum(status in NEEDS_YOU for status in statuses),
        latest_seq=latest_seq,
        draft=statuses.count("draft"),
        remaining_h=remaining,
        has_spec=has_spec(name, projects_dir=settings(request).projects_dir),
        template=project.template.name if project and project.template else None,
        unattended=project.run.unattended if project else False,
        run=run,
        run_step=step,
        last_activity=totals.last_activity if totals else None,
        usage=UsageTotal(
            tokens=totals.tokens if totals else 0,
            cost_usd=None if cost is None else cost / 1_000_000,
        ),
        settings_error=problem,
    )
    return summary, listing, project


def _left_behind(request: Request) -> dict[str, ProjectSummary]:
    """Per project, the latest ended creation whose rollback left paths behind."""
    jobs: CreationJobs = request.app.state.creation
    return {
        job.project: ProjectSummary(
            name=job.project,
            done=0,
            total=0,
            run_state="cleanup_failed",
            needs_you=0,
            job_id=job.id,
            left=job.rollback.left if job.rollback else [],
        )
        for job in sorted(jobs.left_behind(), key=lambda job: job.ended_at or 0.0)
    }


@router.get("")
def list_projects(request: Request) -> list[ProjectSummary]:
    """Every workspace; a project whose creation left paths behind is listed as
    ``cleanup_failed`` instead (also when its workspace is gone)."""
    left = _left_behind(request)
    listed = []
    for path in list_workspaces(settings(request).projects_dir):
        try:
            listed.append(
                _creating(request, path.name)
                or left.pop(path.name, None)
                or _summary(request, path.name)[0]
            )
        except Exception:  # deleted while it was read: the others are still listed
            registry: RunRegistry = request.app.state.runs
            if not registry.gone(path.name) and path.is_dir():
                raise
    return listed + list(left.values())


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def create_project(body: CreateProject, request: Request) -> JobStarted:
    """Check the request (422 with its field) and start the creation job."""
    jobs: CreationJobs = request.app.state.creation
    try:
        job = jobs.start(body, settings(request).agents)
    except CreationError as exc:
        raise ApiError(422, "validation_error", exc.message, field=exc.field) from exc
    return JobStarted(job_id=job.id)


def _waiting(name: str, tickets: list[Ticket], request: Request) -> int:
    """How many blocked tickets wait in the unblock queue; 0 when the log can't be read."""
    blocked = {ticket.id for ticket in tickets if ticket.meta.status == "blocked"}
    try:
        return len(blocked & set(queued_unblocks(run_log(request, name)))) if blocked else 0
    except (RunLogError, sqlite3.Error):
        return 0


def _agents_problem(name: str, project: Project | None, request: Request) -> str | None:
    loop: RunLoop = request.app.state.runloop
    if project is None or loop.agents is not None:  # fixed agents aren't checked
        return None
    problems: AgentsProblems = request.app.state.agents_problems
    return problems.of(name, project.agents, loop.home, loop.worktrees_dir)


def _waiting_commands(
    folder: Path, project: Project | None, tickets: list[Ticket]
) -> WaitingCommands | None:
    setup = read_setup(folder) if project is not None else None
    if project is None or setup is None or not setup.existing:
        return None
    open_ids = {ticket.id for ticket in tickets if ticket.meta.status != "done"}
    commands = waiting_commands(setup, project.commands) if setup.ticket in open_ids else []
    return WaitingCommands(ticket=setup.ticket, commands=commands) if commands else None


def _confirmation(name: str, request: Request) -> Confirmation | None:
    try:
        found = unconfirmed(name, plan_in(workspace(request, name)))
    except ProjectError:  # it doesn't load, which ``settings_error`` says
        return None
    if found is None:
        return None
    changes = [ConfirmChange(name=c.name, before=c.before, after=c.after) for c in found.changes]
    return Confirmation(hash=found.hash, first=found.first, changes=changes)


def _context(name: str, request: Request) -> ContextBrief | None:
    try:
        found = context_status(name, projects_dir=settings(request).projects_dir)
    except (OSError, ProjectError):  # ``settings_error`` says why
        return None
    return ContextBrief(state=found.state, offered=found.offered, described=found.described)


def _plan_state(name: str, request: Request) -> PlanState:
    """Every other error is in ``settings_error``."""
    folder = workspace(request, name)
    plan, opened, gone = plan_in(folder), None, False
    registry: RunRegistry = request.app.state.runs
    with suppress(DamagedMove):
        if not registry.held(name) and (move := read_move(folder)) is not None:
            opened = move.to
    try:
        plan.committed  # noqa: B018 - reads it
    except PlanMoved:
        gone = True
    except ProjectError:
        pass
    place: Place = "repository" if plan.in_repository else "machine"
    stayed = None if plan.in_repository else why_stayed(folder)
    return PlanState(place=place, open_move=opened, gone=gone, stayed=stayed)


@router.get("/{name}")
def get_project(name: ProjectName, request: Request) -> ProjectDetail:
    if creating := _creating(request, name):
        return ProjectDetail(
            **creating.model_dump(),
            repo=None,
            default_branch=None,
            remote=None,
            invalid_tickets=0,
            plan=PlanState(place="machine", open_move=None, gone=False),
        )
    summary, listing, project = _summary(request, name)
    tickets, next_ticket, idle, ready = listing.tickets, None, None, 0
    try:
        if tickets:
            can_run, reason = all_ready(tickets), explain_idle(tickets)
            next_ticket, ready = (can_run[0].id if can_run else None), len(can_run)
            if reason is not None:
                idle = IdleView(
                    code=reason.code, ticket_ids=list(reason.ticket_ids), message=reason.message
                )
    except PlanError as exc:
        idle = IdleView(code="invalid_plan", ticket_ids=[], message=str(exc))
    refusal = None
    if project is not None and project.commands.test is None:
        empty = can_choose(project)
        refusal = None if empty else setup_refusal(project)
        if refusal or (next_ticket is not None and not summary.draft and not empty):
            message = no_commands_reason(project)
            idle = IdleView(code="no_commands", ticket_ids=[], message=message)
        elif next_ticket is not None and summary.draft:
            idle = IdleView(
                code="plan_not_approved", ticket_ids=[], message="the plan is not approved yet"
            )
        next_ticket, ready = None, 0
    context = _context(name, request)
    described = context is not None and context.described
    return ProjectDetail(
        **summary.model_dump(),
        repo=str(project.repo) if project else None,
        default_branch=project.default_branch if project else None,
        remote=project.git.remote if project else None,
        invalid_tickets=len(listing.invalid),
        plan=_plan_state(name, request),
        next_ticket=next_ticket,
        ready=ready,
        unblock_queued=_waiting(name, tickets, request),
        idle=idle,
        setup_refusal=refusal,
        waiting_commands=_waiting_commands(workspace(request, name), project, tickets),
        agents_problem=_agents_problem(name, project, request),
        confirmation=_confirmation(name, request),
        commands_check=failed_checks(workspace(request, name), project.commands) if project else [],
        tags_problem=tags_problem(project) if project else None,
        first_plan=project is not None and is_first_plan(project, tickets, described),
        context=context,
        needs_model=project is not None and needs_model(project.agents),
    )


@router.post("/{name}/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_commands(name: ProjectName, body: Confirm, request: Request) -> None:
    """Confirm the values with this hash, so that the project may run; an unattended run that
    waited for it goes on. 409 when the repository has other values by now."""
    with service_errors():
        confirm(name, plan_in(workspace(request, name)), body.hash)
    go_on(request.app.state.runloop, name)


@router.post("/{name}/plan/stayed/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_stayed(name: ProjectName, request: Request) -> None:
    """Never say again why the plan stayed on this machine."""
    forget_stayed(workspace(request, name))


def _settings_data(name: str, request: Request) -> dict[str, Any]:
    with service_errors():
        project = load_project(name, projects_dir=settings(request).projects_dir)
    return project.model_dump(mode="json", exclude_unset=True)


@router.get("/{name}/settings")
def get_settings(name: ProjectName, request: Request, response: Response) -> SettingsFile:
    plan = plan_in(workspace(request, name))
    data = _settings_data(name, request)
    with service_errors():
        response.headers["ETag"] = etag_of(plan.read_settings())
    return SettingsFile(settings=data)


@router.put("/{name}/settings")
def put_settings(
    name: ProjectName,
    body: SettingsFile,
    request: Request,
    response: Response,
    if_match: IfMatch = None,
) -> SettingsFile:
    folder = workspace(request, name)
    expected = require_if_match(if_match)
    with service_errors():
        project = parse_project(name, body.settings)
        loop: RunLoop = request.app.state.runloop
        if loop.active(name):
            before = load_project(name, projects_dir=settings(request).projects_dir)
            if project.commands != before.commands:
                raise ApiError(409, "conflict", COMMANDS_IN_USE)
        try:
            response.headers["ETag"] = write_if_match(
                folder,
                lambda: plan_in(folder).read_settings(),  # again after a commit
                expected,
                lambda: save_project(project, projects_dir=settings(request).projects_dir),
            )
        except EditConflict as exc:
            raise edit_conflict(exc, SettingsFile(settings=_settings_data(name, request))) from exc
    if project.tracker is not None:
        request.app.state.tracker.start_if_needed()  # a new tracker block needs no restart
    return SettingsFile(settings=_settings_data(name, request))


@router.get("/{name}/spec")
def get_spec(name: ProjectName, request: Request, response: Response) -> SpecFile:
    with service_errors():
        data = plan_in(workspace(request, name)).read_spec()
    response.headers["ETag"] = etag_of(data)
    return SpecFile(content=data.decode("utf-8", errors="replace"))


@router.put("/{name}/spec")
def put_spec(
    name: ProjectName,
    body: SpecFile,
    request: Request,
    response: Response,
    if_match: IfMatch = None,
) -> SpecFile:
    folder = workspace(request, name)
    projects_dir = settings(request).projects_dir
    expected = require_if_match(if_match)
    with service_errors():
        try:
            response.headers["ETag"] = write_if_match(
                folder,
                lambda: plan_in(folder).read_spec(),
                expected,
                lambda: save_spec(name, body.content, projects_dir=projects_dir),
            )
        except EditConflict as exc:
            current = SpecFile(content=exc.data.decode("utf-8", errors="replace"))
            raise edit_conflict(exc, current) from exc
    return body

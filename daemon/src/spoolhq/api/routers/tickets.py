"""Ticket endpoints: list, read, add and edit tickets (ETag + If-Match), and unblock one with
a note (token required). Edits go through the ticket store, so unchanged keys keep their
bytes, and status changes through the scheduler's transition table."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, Security

from spoolhq.api.errors import ApiError, service_errors
from spoolhq.api.params import (
    IfMatch,
    ProjectName,
    TicketId,
    require_if_match,
    run_log,
    settings,
    workspace,
)
from spoolhq.api.schemas.runs import RunView
from spoolhq.api.schemas.tickets import (
    InvalidTicketView,
    Note,
    TicketDetail,
    TicketList,
    TicketUpdate,
    TicketView,
)
from spoolhq.api.security import bearer_scheme
from spoolhq.services.planner import screens_for
from spoolhq.services.projects import EditConflict, load_project, read_with_etag, write_if_match
from spoolhq.services.runloop import (
    GitHubPoller,
    RunLoop,
    case_counts,
    judged_items,
    main_cases,
    main_withdrawn,
    ticket_runs,
)
from spoolhq.services.runs import queued_unblocks, ticket_activity
from spoolhq.services.scheduler import NewTicket, create_ticket, deletion_warnings, edit_ticket
from spoolhq.services.tickets import (
    Ticket,
    TicketStatus,
    find_ticket_file,
    list_tickets,
    parse_ticket,
)

router = APIRouter(prefix="/api/projects/{name}/tickets", dependencies=[Security(bearer_scheme)])


@router.get("")
def get_tickets(
    name: ProjectName,
    request: Request,
    status: Annotated[TicketStatus | None, Query()] = None,
    phase: Annotated[int | None, Query(ge=0)] = None,
) -> TicketList:
    workspace(request, name)
    projects_dir = settings(request).projects_dir
    with service_errors():
        listing = list_tickets(name, projects_dir=projects_dir, status=status, phase=phase)
        project = load_project(name, projects_dir=projects_dir)
    activity = ticket_activity(run_log(request, name))
    counts = case_counts(project, [ticket.id for ticket in listing.tickets])
    views = [TicketView.of(ticket, activity.get(ticket.id)) for ticket in listing.tickets]
    queued = queued_unblocks(run_log(request, name))
    for view in views:
        view.acceptance_cases = counts.get(view.id)
        view.unblock_queued = view.meta.status == "blocked" and view.id in queued
    return TicketList(
        tickets=views, invalid=[InvalidTicketView.of(invalid) for invalid in listing.invalid]
    )


@router.post("", status_code=201)
def post_ticket(
    name: ProjectName, body: NewTicket, request: Request, response: Response
) -> TicketView:
    """Add a ticket by hand; the daemon assigns the id. The ETag is in the header."""
    workspace(request, name)
    projects_dir = settings(request).projects_dir
    with service_errors():
        known = screens_for(name, [body], projects_dir=projects_dir)
        ticket = create_ticket(name, body, projects_dir=projects_dir, known=known)
    ticket, response.headers["ETag"] = _read(name, ticket.id, request)
    return _warned(name, TicketView.of(ticket), request)


def _warned(name: str, view: TicketView, request: Request) -> TicketView:
    """``view`` with a warning for each ``allow_deletions`` glob matching no repo file."""
    globs = view.meta.allow_deletions
    view.warnings = deletion_warnings(name, globs, projects_dir=settings(request).projects_dir)
    return view


def _read(name: str, ticket_id: str, request: Request) -> tuple[Ticket, str]:
    """The ticket and the ETag of the very bytes it was parsed from."""
    with service_errors():
        path = find_ticket_file(name, ticket_id, projects_dir=settings(request).projects_dir)
        data, etag = read_with_etag(path)
        return parse_ticket(data.decode("utf-8"), path.name), etag


@router.get("/{ticket_id}")
def get_ticket(
    name: ProjectName, ticket_id: TicketId, request: Request, response: Response
) -> TicketDetail:
    """The ticket (its ETag in the header) with its latest run, attempts and git state."""
    workspace(request, name)
    ticket, response.headers["ETag"] = _read(name, ticket_id, request)
    poller: GitHubPoller = request.app.state.github
    with service_errors():
        project = load_project(name, projects_dir=settings(request).projects_dir)
    runs = ticket_runs(project, run_log(request, name), ticket_id, poller.checked_at.get(name))
    cases = main_cases(project, ticket_id)
    withdrawn = main_withdrawn(project, ticket, cases) if cases else ()
    view = TicketView.of(ticket)
    if view.meta.status == "blocked":
        view.unblock_queued = ticket_id in queued_unblocks(run_log(request, name))
    judged = judged_items(project, run_log(request, name), ticket)
    return TicketDetail.of_runs(view, runs, cases, withdrawn, judged)


@router.put("/{ticket_id}")
def put_ticket(
    name: ProjectName,
    ticket_id: TicketId,
    body: TicketUpdate,
    request: Request,
    response: Response,
    if_match: IfMatch = None,
) -> TicketView:
    folder = workspace(request, name)
    expected = require_if_match(if_match)
    projects_dir = settings(request).projects_dir
    with service_errors():
        path = find_ticket_file(name, ticket_id, projects_dir=projects_dir)
        known = screens_for(name, [body.meta], projects_dir=projects_dir)
        try:
            response.headers["ETag"] = write_if_match(
                folder,
                path,
                expected,
                lambda: edit_ticket(
                    name, ticket_id, body.meta, body.body, projects_dir=projects_dir, known=known
                ),
            )
        except EditConflict as exc:
            current = TicketView.of(parse_ticket(exc.data.decode("utf-8"), path.name))
            raise ApiError(
                412, "edit_conflict", str(exc), etag=exc.etag, current=current.model_dump()
            ) from exc
    return _warned(name, TicketView.of(_read(name, ticket_id, request)[0]), request)


@router.post("/{ticket_id}/unblock")
def unblock_ticket(name: ProjectName, ticket_id: TicketId, body: Note, request: Request) -> RunView:
    """Continue a blocked ticket's run with your note: a new attempt whose prompt has it."""
    loop: RunLoop = request.app.state.runloop
    with service_errors():
        return RunView.of(loop.unblock(name, ticket_id, body.note, body.reset_retries))

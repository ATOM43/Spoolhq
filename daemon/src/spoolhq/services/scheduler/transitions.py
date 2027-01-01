"""Which status changes are allowed, and applying one to a ticket file."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from spoolhq.services.projects import edit_lock
from spoolhq.services.scheduler.create import (
    NO_UI,
    UiScreens,
    screen_problems,
    ticket_files_lock,
    tickets_lock,
)
from spoolhq.services.scheduler.errors import TicketEditError, TicketLockedError, TransitionError
from spoolhq.services.scheduler.graph import validate_plan
from spoolhq.services.scheduler.schedule import waiting_on
from spoolhq.services.tickets import (
    LOCAL_FIELDS,
    TICKET_STATUSES,
    Ticket,
    TicketMeta,
    TicketState,
    TicketStatus,
    check_stays_approved,
    commit_ticket,
    is_changed,
    list_tickets,
    load_ticket,
    parse_done_when,
    parse_ticket,
    project_run_data,
    render_approved,
    save_ticket,
)
from spoolhq.services.tickets.errors import source_name

# The only source of truth for status changes; docs/scheduler.md shows the same table.
TRANSITIONS: Mapping[TicketStatus, tuple[TicketStatus, ...]] = {
    "draft": ("ready",),
    "ready": ("draft", "running"),
    # → ready: cancelled or interrupted
    "running": ("ready", "awaiting_approval", "blocked", "done"),
    # → running: changes requested; → ready: its acceptance cases could not be written;
    # → blocked: rejected or PR closed; → done: merged
    "awaiting_approval": ("running", "ready", "blocked", "done"),
    # → running: unblocked
    "blocked": ("ready", "running"),
    "done": (),  # final
}


def parse_status(value: str) -> TicketStatus:
    """``value`` as a status; raises TransitionError if it is not one."""
    if value not in TICKET_STATUSES:
        raise TransitionError(
            f"unknown status {value!r}; expected one of: {', '.join(TICKET_STATUSES)}"
        )
    return cast(TicketStatus, value)


def check_transition(ticket: Ticket, new_status: str, plan: Sequence[Ticket]) -> None:
    """Raise TransitionError unless ``ticket`` may move to ``new_status``.

    The move must be in ``TRANSITIONS``, and moving to ``running`` also needs every
    dependency to be ``done`` (which needs a valid plan: PlanError otherwise). Setting
    the status a ticket already has is allowed and changes nothing.
    """
    status = parse_status(new_status)
    current = ticket.meta.status
    if status == current:
        return
    allowed = TRANSITIONS[current]
    if status not in allowed:
        reason = (
            f"{current} is final"
            if not allowed
            else f"from {current} a ticket can move to {' or '.join(allowed)}"
        )
        raise TransitionError(f"{ticket.id}: {current} → {status} is not allowed; {reason}")
    if status == "running":
        unmet = waiting_on(ticket, plan)
        if unmet:
            raise TransitionError(f"{ticket.id} cannot start: waits for {', '.join(unmet)}")


@dataclass(frozen=True)
class TransitionResult:
    ticket: Ticket
    previous: TicketStatus

    @property
    def changed(self) -> bool:
        return self.ticket.meta.status != self.previous


def apply_transition(
    project: str, ticket_id: str, new_status: str, *, projects_dir: Path
) -> TransitionResult:
    """Check the move of ``ticket_id`` to ``new_status`` and save it.

    Only the ``status`` line of the file changes; setting the same status writes
    nothing. Starting a ticket (``running``) is refused while any ticket file of the
    project is invalid, since its dependencies could not be checked. The files are read
    and written under ``ticket_files_lock``, so a plan being written is never seen half done.
    """
    status = parse_status(new_status)
    workspace = project_run_data(project, projects_dir=projects_dir)
    with ticket_files_lock(workspace):
        return _apply(project, ticket_id, status, projects_dir=projects_dir)


def _apply(
    project: str, ticket_id: str, status: TicketStatus, *, projects_dir: Path
) -> TransitionResult:
    ticket = load_ticket(project, ticket_id, projects_dir=projects_dir)
    previous = ticket.meta.status
    listing = list_tickets(project, projects_dir=projects_dir)
    if status == "running" and status != previous and listing.invalid:
        names = ", ".join(source_name(invalid.file_name) for invalid in listing.invalid)
        raise TransitionError(
            f"{ticket.id} cannot start: some ticket files are invalid ({names}); "
            "run `spool plan check`"
        )
    check_transition(ticket, status, listing.tickets)
    # Done already, by the repository: what the state file still says has to go.
    if status != previous or (ticket.approved and status == "done"):
        ticket.meta.status = status
        save_ticket(project, ticket, projects_dir=projects_dir)
    return TransitionResult(ticket, previous)


LOCKED: Mapping[TicketStatus, str] = {
    "running": "running",
    "awaiting_approval": "waiting for approval",
}


def edit_ticket(
    project: str,
    ticket_id: str,
    meta: TicketMeta,
    body: str,
    *,
    projects_dir: Path,
    known: UiScreens = NO_UI,
) -> Ticket:
    """Save a whole edited ticket (frontmatter and body) through the ticket store, so
    only changed keys are rewritten; a status change must be allowed by ``TRANSITIONS``.

    Refused while the ticket runs or waits for approval (TicketLockedError), and when
    changed dependencies are unknown or make a cycle, a changed body has no "Done
    when" items, or changed screens aren't in ``known`` (TicketEditError
    naming the field); nothing is written then. Only what the edit changes is checked, so an
    old ticket can still be fixed one part at a time. The caller holds the project's edit
    lock. An approved ticket in the repository is changed with a commit there; a new status
    or tracker reference comes after it, in the state file."""
    ticket = load_ticket(project, ticket_id, projects_dir=projects_dir)
    before = (ticket.meta.status, ticket.meta.tracker_ref)
    _apply_edit(project, ticket, meta, body, projects_dir=projects_dir, known=known)
    if not ticket.approved:
        save_ticket(project, ticket, projects_dir=projects_dir)
        return ticket
    if is_changed(ticket):
        commit_ticket(project, ticket, render_approved(ticket), projects_dir=projects_dir)
    if (meta.status, meta.tracker_ref) != before:
        with tickets_lock(project_run_data(project, projects_dir=projects_dir)):
            now = load_ticket(project, ticket_id, projects_dir=projects_dir)
            _check_unlocked(now)  # it may have started during the commit
            check_transition(now, meta.status, _others(project, ticket_id, projects_dir))
            now.meta.status, now.meta.tracker_ref = meta.status, meta.tracker_ref
            save_ticket(project, now, projects_dir=projects_dir)
    return load_ticket(project, ticket_id, projects_dir=projects_dir)


def save_ticket_text(
    project: str, opened: Ticket, text: str, *, projects_dir: Path, known: UiScreens = NO_UI
) -> None:
    """Commit ``text`` as the file of an approved ticket in the repository, with the checks of
    ``edit_ticket``. ``opened`` is the ticket that ``text`` was made from."""
    with edit_lock(project_run_data(project, projects_dir=projects_dir)):
        ticket = load_ticket(project, opened.id, projects_dir=projects_dir)
        state = TicketState.model_validate(ticket.meta.model_dump(include={*LOCAL_FIELDS}))
        new = parse_ticket(text, opened.file_name, state)
        _apply_edit(project, ticket, new.meta, new.body, projects_dir=projects_dir, known=known)
        commit_ticket(project, opened, text, projects_dir=projects_dir)


def _check_unlocked(ticket: Ticket) -> None:
    if ticket.meta.status in LOCKED:
        raise TicketLockedError(f"{ticket.id} is locked while {LOCKED[ticket.meta.status]}")


def _others(project: str, ticket_id: str, projects_dir: Path) -> list[Ticket]:
    listing = list_tickets(project, projects_dir=projects_dir)
    return [ticket for ticket in listing.tickets if ticket.id != ticket_id]


def _apply_edit(
    project: str,
    ticket: Ticket,
    meta: TicketMeta,
    body: str,
    *,
    projects_dir: Path,
    known: UiScreens,
) -> None:
    """Check the edit and make it in ``ticket``, which isn't saved."""
    ticket_id = ticket.id
    _check_unlocked(ticket)
    check_stays_approved(ticket, meta.status)
    plan = _others(project, ticket_id, projects_dir)
    if meta.status != ticket.meta.status:
        check_transition(ticket, meta.status, plan)
    deps_changed = meta.depends_on != ticket.meta.depends_on
    unknown = sorted(set(meta.depends_on) - {t.id for t in plan}) if deps_changed else []
    if unknown:
        raise TicketEditError(
            f"{ticket_id} depends on {', '.join(unknown)}, which does not exist",
            "meta.depends_on",
        )
    if body != ticket.body and not parse_done_when(body)[0]:
        raise TicketEditError("“Done when” needs at least one checklist item", "done_when")
    for screen_problem in screen_problems(
        meta.screens if meta.screens != ticket.meta.screens else (),
        meta.ui_shell and not ticket.meta.ui_shell,
        known,
    ):
        raise TicketEditError(screen_problem.message, f"meta.{screen_problem.field}")
    # An edit never moves a ticket to another feature.
    meta = meta.model_copy(update={"feature": ticket.meta.feature})
    ticket.meta, ticket.body = meta, body
    for problem in validate_plan([*plan, ticket]) if deps_changed else []:
        if problem.code == "cycle" and ticket_id in problem.ticket_ids:
            raise TicketEditError(problem.message, "meta.depends_on")

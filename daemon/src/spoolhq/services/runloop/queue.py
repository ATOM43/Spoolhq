"""Unblocking several tickets with one note (T130): the queue they wait in, which ticket a
run takes next, and picking a queued one up again.

The queue is in the run log (``runs/queue.py``); a ticket stays ``blocked`` until its turn.
Like ``approval.py``, the functions use the run loop's own helpers; all but
``unblock_several`` and ``leave`` expect the loop's lock. See
``docs/run-loop.md#the-unblock-queue``.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from spoolhq.services.projects import Project
from spoolhq.services.runloop import inputs, standing, starting
from spoolhq.services.runloop.model import (
    Begin,
    CannotUnblockError,
    Mode,
    NotFoundError,
    record_phase,
    usable_note,
    user_errors,
)
from spoolhq.services.runloop.retries import record_unblock
from spoolhq.services.runs import (
    UNBLOCK_QUEUE,
    UNBLOCKED_BY_USER,
    AttemptKind,
    EventKind,
    QueuedUnblock,
    Run,
    RunLog,
    RunStatus,
    leave_queue,
    load_session,
    queue_unblocks,
    queued_unblocks,
    run_mode,
)
from spoolhq.services.scheduler.graph import sort_tickets
from spoolhq.services.scheduler.schedule import all_ready
from spoolhq.services.tickets import Ticket

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop

Then = Literal["run_all", "stop"]
"""What follows the queue: every ready ticket, as in ``run all``, or nothing."""


def stored_mode(run_log: RunLog, run: Run) -> Mode | None:
    """What ``run`` works through. One from before T130 has no mode, but its unattended
    session says that it is a ``run all``."""
    if mode := run_mode(run_log, run.id):
        return cast("Mode", mode)
    return "all" if load_session(run_log, run.id) is not None else None


def next_ticket(loop: "RunLoop", project: str, run_log: RunLog, mode: Mode) -> Ticket | None:
    """The first queued ticket in plan order (still ``blocked``), else for ``all`` the next
    ready one that the active run hasn't tried to start already."""
    tickets = loop._listing(project).tickets
    if waiting := queued_unblocks(run_log):
        for ticket in sort_tickets(tickets):
            if ticket.id in waiting and ticket.meta.status == "blocked":
                return ticket
    if mode == "queue":
        return None
    active = loop._active.get(project)
    tried = active.not_again if active is not None else set()
    return next((ticket for ticket in all_ready(tickets) if ticket.id not in tried), None)


def take(
    loop: "RunLoop",
    settings: Project,
    workspace: Path,
    run_log: RunLog,
    ticket_id: str,
    mode: Mode,
    behind: str | None,
) -> tuple[Run, Begin, AttemptKind]:
    """Unblock a queued ticket: it leaves the queue and gets its note in one event, so a
    ticket that blocks again is never taken twice; then its kept run goes on, or starts from
    the beginning when it never did."""
    run = leave_with_note(run_log, ticket_id)
    where = (loop, settings, workspace, run_log, run)
    with standing.as_before(loop, settings.name, run_log, run):
        if inputs.never_started(loop, settings, run_log, run):
            return run, inputs.begin_again(*where, mode, behind), AttemptKind.INITIAL
        ctx = starting.reopen(*where)
        text = f"{ticket_id} · unblocked (run {run.id})"
        record_phase(run_log, run.id, "resumed", text, mode=mode)
        return run, ctx, AttemptKind.PR_CHANGES


def leave_with_note(run_log: RunLog, ticket_id: str) -> Run:
    """The queued ticket's kept run, which has the note from the queue now."""
    said = queued_unblocks(run_log)[ticket_id]
    [run] = run_log.list_runs(ticket_id=ticket_id, limit=1)
    note = {"user_note": said.note, UNBLOCK_QUEUE: None}
    record_unblock(run_log, run.id, UNBLOCKED_BY_USER, note, reset=said.reset_retries)
    return run


def _blocked_runs(
    loop: "RunLoop", settings: Project, run_log: RunLog, tickets: Sequence[str]
) -> dict[int, str]:
    """Each ticket's kept run; CannotUnblockError names every ticket that has none."""
    tickets_by_id = {t.id: t for t in loop._listing(settings.name).tickets}
    statuses = {ticket_id: t.meta.status for ticket_id, t in tickets_by_id.items()}
    manager, runs, problems = loop._manager(settings), {}, {}
    for ticket_id in dict.fromkeys(tickets):
        latest = run_log.list_runs(ticket_id=ticket_id, limit=1)
        if (status := statuses.get(ticket_id)) is None:
            problems[ticket_id] = f"{ticket_id} not found in '{settings.name}'"
        elif status != "blocked":
            problems[ticket_id] = f"{ticket_id} is {status}, not blocked"
        elif not latest or latest[0].status is not RunStatus.BLOCKED:
            problems[ticket_id] = f"{ticket_id} has no blocked run to go on with"
        elif inputs.never_started(loop, settings, run_log, latest[0]):
            if why := inputs.not_ready(settings, tickets_by_id[ticket_id]):
                problems[ticket_id] = f"{ticket_id} stays blocked: {why}"
            else:
                runs[latest[0].id] = ticket_id
        elif manager.resume(ticket_id) is None:
            problems[ticket_id] = f"the worktree of {ticket_id} is gone; discard the ticket"
        else:
            runs[latest[0].id] = ticket_id
    if problems:
        raise CannotUnblockError(problems)
    return runs


def unblock_several(
    loop: "RunLoop",
    project: str,
    tickets: Sequence[str],
    note: str,
    reset_retries: bool = True,
    then: Then = "run_all",
) -> Run:
    """Queue blocked ``tickets`` with one note, all or none, and start on the first, or
    leave them to the active ``run all``; the project's active run. A single ticket's run
    refuses it. ``then: run_all`` makes a run of the queue alone go on like ``run all``."""
    note = usable_note(note)
    settings, _, run_log = loop._project(project)
    unblock = QueuedUnblock(note, reset_retries)

    def enqueue() -> None:
        with user_errors():
            runs = _blocked_runs(loop, settings, run_log, tickets)
        queue_unblocks(run_log, runs, unblock)

    with loop._mutex:
        active = loop._active.get(project)
        if active is not None:
            if not active.goes_on() or active.ending:
                loop._check_free(project)
            enqueue()
            if then == "run_all" and active.mode == "queue":
                active.mode = "all"
                payload = {"message": "goes on with run all", "run_mode": active.mode}
                run_log.append_event(active.run_id, EventKind.LOG, payload)
            return run_log.get_run(active.run_id)
    return loop.start(project, "all" if then == "run_all" else "queue", enqueue=enqueue)


def leave(loop: "RunLoop", project: str, ticket_id: str) -> None:
    """Take a ticket out of the queue; it stays blocked."""
    _, _, run_log = loop._project(project)
    with loop._mutex:
        if not drop(run_log, ticket_id):
            raise NotFoundError(f"{ticket_id} isn't waiting to be unblocked")


def drop(run_log: RunLog, ticket_id: str) -> bool:
    """Whether the ticket was in the queue; it isn't any more."""
    if ticket_id not in queued_unblocks(run_log):
        return False
    [run] = run_log.list_runs(ticket_id=ticket_id, limit=1)
    leave_queue(run_log, run.id, f"{ticket_id} was taken out of the unblock queue")
    return True

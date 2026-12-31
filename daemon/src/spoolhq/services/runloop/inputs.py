"""Tickets whose ``inputs`` aren't in the repository, and runs that never got started.

A ticket's files are checked on the default branch before anything is made for it. When one
isn't ready, the ticket is blocked with the paths: a run row that says why, but no worktree, no
attempt and no agent. Unblocking checks again and then starts the ticket from the beginning.
Like ``approval.py``, the functions use the run loop's own helpers and expect its lock. See
``docs/run-loop.md#files-a-ticket-reads``.
"""

from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from spoolhq.services.git import ensure_clean, ensure_no_operation_in_progress
from spoolhq.services.projects import Project
from spoolhq.services.runloop import delivered, queue
from spoolhq.services.runloop.lock import take_run_lock
from spoolhq.services.runloop.model import (
    Active,
    Flags,
    InputsNotReadyError,
    Mode,
    RunContext,
    record_phase,
    user_errors,
)
from spoolhq.services.runloop.retries import record_unblock
from spoolhq.services.runloop.unattended import Session
from spoolhq.services.runs import UNBLOCK_QUEUE, UNBLOCKED_BY_USER, AttemptKind, Run, RunLog
from spoolhq.services.runs import RunStatus as Status
from spoolhq.services.scheduler import WHAT_TO_DO, input_problems
from spoolhq.services.tickets import Ticket, load_ticket

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop


def not_ready(settings: Project, ticket: Ticket) -> str | None:
    """Why ``ticket`` can't start with the files on the default branch, or None."""
    if not (found := input_problems([ticket], settings)):
        return None
    listed = ", ".join(map(str, found))
    return f"files it reads aren't ready: {listed}. {WHAT_TO_DO}, then unblock the ticket"


def block(
    loop: "RunLoop", settings: Project, run_log: RunLog, ticket: Ticket, mode: Mode, why: str
) -> None:
    """End ``ticket`` as blocked before it started."""
    run = loop._open(settings, run_log, ticket, mode)
    record_phase(run_log, run.id, "blocked", f"{ticket.id} · blocked · {why}")
    run_log.set_run_status(run.id, Status.BLOCKED, why)
    loop._ticket_status(settings.name, ticket.id, "blocked")


def first_to_start(
    loop: "RunLoop",
    settings: Project,
    run_log: RunLog,
    ticket: Ticket,
    mode: Mode,
    behind: str | None,
) -> Ticket:
    """``ticket``, unless files it reads aren't ready: then it is blocked, and an unattended
    ``run all`` takes the next one. InputsNotReadyError when none is left to start, or when
    the repository couldn't be brought up to date (``behind``); then ``ticket`` is blocked. One
    whose merge is gone from main is refused as it is."""
    if behind is not None and ticket.meta.status == "ready":
        stale = delivered.NOT_FRESH.format(ticket=ticket.id, error=behind)
        block(loop, settings, run_log, ticket, mode, stale)
        raise InputsNotReadyError(f"{ticket.id} is blocked: {stale}")
    while ticket.meta.status == "ready":
        if gone := delivered.merge_gone(settings, ticket.id):
            raise InputsNotReadyError(gone)
        if (why := not_ready(settings, ticket)) is None:
            break
        block(loop, settings, run_log, ticket, mode, why)
        goes_on = settings.run.unattended and mode == "all"
        following = queue.next_ticket(loop, settings.name, run_log, mode) if goes_on else None
        if following is None:
            raise InputsNotReadyError(f"{ticket.id} is blocked: {why}")
        ticket = following
    return ticket


def never_started(loop: "RunLoop", settings: Project, run_log: RunLog, run: Run) -> bool:
    """Whether the blocked ``run`` has nothing to go on with: no attempt and no worktree."""
    if run_log.list_attempts(run.id):
        return False
    return loop._manager(settings).resume(run.ticket_id) is None


def begin_again(
    loop: "RunLoop",
    settings: Project,
    workspace: Path,
    run_log: RunLog,
    run: Run,
    mode: Mode,
    behind: str | None,
) -> partial[RunContext]:
    """The blocked or paused ``run``, which never started, running again: the call that starts
    its ticket from the beginning. InputsNotReadyError, with nothing changed, while files it
    reads aren't ready, when someone else delivered it, or when the repository couldn't be
    brought up to date (``behind``, from before the lock); NotConfirmedError when the
    repository's commands changed."""
    paused = run.status is Status.PAUSED
    was, expected = ("paused", "running") if paused else ("blocked", "blocked")
    if behind is not None:
        stale = delivered.NOT_FRESH.format(ticket=run.ticket_id, error=behind)
        raise InputsNotReadyError(f"{run.ticket_id} stays {was}: {stale}")
    settings = loop._project(settings.name, to_run=True)[0]  # as the repository has it now
    ticket = load_ticket(settings.name, run.ticket_id, projects_dir=loop.projects_dir)
    if ticket.meta.status != expected:
        raise InputsNotReadyError(f"{ticket.id} is {ticket.meta.status}, not {expected}")
    if why := delivered.merge_gone(settings, ticket.id) or not_ready(settings, ticket):
        raise InputsNotReadyError(f"{ticket.id} stays {was}: {why}")
    if paused:
        run = run_log.set_run_status(run.id, Status.RUNNING)
    else:
        loop._ticket_status(settings.name, ticket.id, "running")
        run = run_log.reopen_run(run.id)
    text = f"{ticket.id} · {'resumed' if paused else 'unblocked'} (run {run.id})"
    record_phase(run_log, run.id, "resumed", text, mode=mode)
    return partial(loop._begin, settings, workspace, run_log, ticket, run, mode)


def unblock(
    loop: "RunLoop",
    settings: Project,
    workspace: Path,
    run_log: RunLog,
    run: Run,
    note: str,
    behind: str | None,
) -> Run:
    """Start the ticket of a blocked ``run`` that never started; its first agent gets
    ``note``."""
    said = {"user_note": note, UNBLOCK_QUEUE: None}  # not again from the queue
    unblocked = partial(record_unblock, run_log, run.id, UNBLOCKED_BY_USER, said, reset=False)
    return _start_over(loop, settings, workspace, run_log, run, "ticket", None, unblocked, behind)


def resume(
    loop: "RunLoop",
    settings: Project,
    workspace: Path,
    run_log: RunLog,
    run: Run,
    behind: str | None,
) -> Run:
    """Start the ticket of a paused ``run`` that never started, and go on as what it was."""
    session = Session.load(settings, run_log, run)
    mode = queue.stored_mode(run_log, run) or "ticket"
    where = (settings, workspace, run_log)
    started = _start_over(loop, *where, run, mode, session, lambda: None, behind)
    loop.timer.cancel(settings.name)
    return started


def _start_over(
    loop: "RunLoop",
    settings: Project,
    workspace: Path,
    run_log: RunLog,
    run: Run,
    mode: Mode,
    session: Session | None,
    begun: Callable[[], None],
    behind: str | None,
) -> Run:
    project = settings.name
    lock = take_run_lock(workspace, project)
    try:
        with user_errors():
            ensure_no_operation_in_progress(settings.repo_path)
            ensure_clean(settings.repo_path)
            begin = begin_again(loop, settings, workspace, run_log, run, mode, behind)
    except BaseException:
        lock.release()
        raise
    begun()
    active = Active(run.ticket_id, run.id, Flags(), lock=lock, session=session, mode=mode)
    loop._active[project] = active
    loop._spawn(active, begin, AttemptKind.INITIAL)
    return run_log.get_run(run.id)

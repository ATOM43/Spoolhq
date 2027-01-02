"""What a run and its ticket say after something failed (T175): a request that couldn't start
its worker leaves both as they were, and a run that nothing works on any more isn't ``running``.

Like ``approval.py``, the functions use the run loop's own helpers; callers hold its lock.
See ``docs/run-loop.md#how-a-run-always-ends``.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from spoolhq.core.daemon_lock import DaemonLock
from spoolhq.services.runloop.lock import take_run_lock
from spoolhq.services.runloop.resume import RESUME_DELAY
from spoolhq.services.runs import Run, RunKind, RunLog
from spoolhq.services.runs import RunStatus as Status

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop

logger = logging.getLogger(__name__)

FITS = {
    Status.RUNNING: "running",
    Status.PAUSED: "running",
    Status.INTERRUPTED: "running",
    Status.AWAITING_APPROVAL: "awaiting_approval",
    Status.BLOCKED: "blocked",
    Status.CANCELLED: "ready",
    Status.DONE: "done",
}
"""The ticket's status for each of its latest run."""
MOST_ERROR = 2_000
"""How much of an error's text a reason quotes: a reason is stored in several events."""
UNFINISHED = (
    "SpoolHQ couldn't finish this run: {error}. Look at what is there, then unblock the ticket "
    "or discard it"
)


def error_text(exc: BaseException) -> str:
    return (str(exc) or type(exc).__name__).rstrip().removesuffix(".")[:MOST_ERROR]


def unfinished(exc: BaseException | None) -> str:
    return UNFINISHED.format(error=error_text(exc) if exc is not None else "it ended unexpectedly")


def close_open(run_log: RunLog, reason: str, *, merged: int | None = None) -> list[Run]:
    """Block every ticket run that is still ``running``, for when nothing works in the project;
    the run ``merged`` is done instead. The runs it closed."""
    closed = []
    for run in run_log.list_runs(limit=100_000):
        if run.kind is RunKind.TICKET and run.status is Status.RUNNING:
            done = run.id == merged
            status = Status.DONE if done else Status.BLOCKED
            closed.append(run_log.set_run_status(run.id, status, None if done else reason))
    return closed


def fit_tickets(loop: "RunLoop", project: str, run_log: RunLog) -> None:
    """Give each ticket that is still ``running`` the status that its latest run has."""
    latest: dict[str, Run] = {}
    for run in run_log.list_runs(limit=100_000):  # newest first
        if run.kind is RunKind.TICKET:
            latest.setdefault(run.ticket_id, run)
    for ticket in loop._listing(project).tickets:
        if ticket.meta.status == "running" and ticket.id in latest:
            if (fits := FITS[latest[ticket.id].status]) != "running":
                loop._ticket_status(project, ticket.id, fits)


def put_right(
    loop: "RunLoop", project: str, run_log: RunLog, reason: str, *, merged: int | None = None
) -> list[Run]:
    """Both, each on its own, so that one that fails never stops the other."""
    closed: list[Run] = []
    try:
        closed = close_open(run_log, reason, merged=merged)
    except Exception:
        logger.exception("cannot record the end of a run", extra={"project": project})
    try:
        fit_tickets(loop, project, run_log)
    except Exception:
        logger.exception("cannot set a ticket's status", extra={"project": project})
    return closed


@contextmanager
def as_before(loop: "RunLoop", project: str, run_log: RunLog, run: Run) -> Iterator[None]:
    """When the block fails with ``run`` ``running`` by now, the run and its ticket go back to
    what ``run`` says. One that the block ended itself stays so."""
    try:
        yield
    except BaseException as exc:
        try:
            if run_log.get_run(run.id).status is Status.RUNNING:
                reset = datetime.fromisoformat(run.reset_at) if run.reset_at else None
                run_log.set_run_status(run.id, run.status, run.reason, reset_at=reset)
        except Exception:
            logger.exception("cannot put the run back", extra={"run_id": run.id})
        put_right(loop, project, run_log, unfinished(exc))
        raise


@contextmanager
def taken(loop: "RunLoop", workspace: Path, project: str, run_log: RunLog) -> Iterator[DaemonLock]:
    """The run lock, for a block that ends with starting the worker, which then has it. When the
    block fails, the lock and the project's place are free again or what they were, and a run
    that it opened is closed."""
    before, due = loop._active.get(project), loop.timer.due_at(project)
    lock = take_run_lock(workspace, project)
    try:
        yield lock
    except BaseException as exc:
        try:
            put_right(loop, project, run_log, unfinished(exc))
            if before is None:
                loop._active.pop(project, None)
            else:
                loop._active[project] = before
            if due is not None:
                loop.timer.schedule(project, due - RESUME_DELAY)
        finally:
            lock.release()
        raise

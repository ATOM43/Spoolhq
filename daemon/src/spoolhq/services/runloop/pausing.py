"""Recording that a run stopped, and pausing one that no attempt runs in: before a ticket,
and while it starts, for an outage (T158) or an unexpected error (T175).

Like ``approval.py``, the functions use the run loop's own helpers.
"""

from typing import TYPE_CHECKING

from spoolhq.services.runloop import crash, outage
from spoolhq.services.runloop.model import Active, Ending, EndKind, record_phase
from spoolhq.services.runs import Run, RunLog, RunStatus, format_ts

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop

BY_USER = Ending(EndKind.PAUSED, "paused by the user")


def record(
    loop: "RunLoop", project: str, run_log: RunLog, run_id: int, ticket_id: str, ending: Ending
) -> Run:
    """A run that ends ``blocked``, its ticket too, or is ``paused``, with its timer."""
    kind, text = ending.kind, f"{ticket_id} · {ending.kind} · {ending.reason}"
    if kind is EndKind.BLOCKED:
        record_phase(run_log, run_id, "blocked", text)
        run = run_log.set_run_status(run_id, RunStatus.BLOCKED, ending.reason)
        loop._ticket_status(project, ticket_id, "blocked")
        return run
    if ending.reset_at is not None:
        text += f"; resumes at {format_ts(loop.timer.schedule(project, ending.reset_at))}"
    record_phase(run_log, run_id, "paused", text)
    return run_log.set_run_status(run_id, RunStatus.PAUSED, ending.reason, reset_at=ending.reset_at)


def hold(loop: "RunLoop", project: str, active: Active, away: outage.OutageError) -> None:
    """Pause ``active``, whose ticket has no attempt yet, until the network is back; its
    worker ends. A pause the user asked for meanwhile has no next try."""
    run_log = loop._registry.get(project).run_log
    with loop._mutex:
        if active.flags.pause.is_set():
            ending = BY_USER
        else:
            ending = outage.ending(run_log, active.run_id, away, loop.clock())
        _stop(loop, project, run_log, active, ending)


def broken(loop: "RunLoop", project: str, active: Active, exc: Exception) -> None:
    """The same for an unexpected error while the ticket of ``active`` starts
    (``crash.stop``). What the user asked for meanwhile wins over it: a cancel follows as soon
    as the worker is gone, and a run that the daemon's shutdown cut off stays for recovery."""
    run_log = loop._registry.get(project).run_log
    with loop._mutex:
        if active.flags.stop.is_set():
            return
        asked = active.flags.pause.is_set() or active.flags.cancel.is_set()
        ending = BY_USER if asked else crash.stop(run_log, active.ticket_id, exc)
        _stop(loop, project, run_log, active, ending)


def _stop(loop: "RunLoop", project: str, run_log: RunLog, active: Active, ending: Ending) -> None:
    record(loop, project, run_log, active.run_id, active.ticket_id, ending)
    active.waits = ending.kind is EndKind.PAUSED
    if active.session is not None:
        active.session.save(run_log, active.run_id)

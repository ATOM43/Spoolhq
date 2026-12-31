"""Recording that a run stopped, and pausing one that no attempt runs in: before a ticket,
and while its acceptance cases are written (T158).

Like ``approval.py``, the functions use the run loop's own helpers.
"""

from typing import TYPE_CHECKING

from spoolhq.services.runloop import outage
from spoolhq.services.runloop.model import Active, Ending, EndKind, record_phase
from spoolhq.services.runs import Run, RunLog, RunStatus, format_ts

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop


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
            ending = Ending(EndKind.PAUSED, "paused by the user")
        else:
            ending = outage.ending(run_log, active.run_id, away, loop.clock())
        record(loop, project, run_log, active.run_id, active.ticket_id, ending)
        if active.session is not None:
            active.session.save(run_log, active.run_id)
        active.waits = ending.kind is EndKind.PAUSED

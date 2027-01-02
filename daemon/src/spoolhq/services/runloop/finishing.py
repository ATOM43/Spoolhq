"""The very end of a worker, whatever happened before (T175): no run stays ``running``, its
ticket fits to it, and the project is free unless the run is paused.

See ``docs/run-loop.md#how-a-run-always-ends``.
"""

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from spoolhq.services.runloop import confirming, standing
from spoolhq.services.runloop.model import Active, Ending, EndKind, RunPlace, record_phase
from spoolhq.services.runs import RunStatus

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop

logger = logging.getLogger(__name__)


def finish(
    loop: "RunLoop", active: Active, place: RunPlace, ending: Ending, failed: Exception | None
) -> None:
    """Check what the worker of ``active`` leaves, put right what isn't so, and let go of the
    project. Each step is tried on its own. When the run log can't be written either, the next
    start marks the run ``interrupted``. ``ending`` is that of the last ticket, ``failed`` what
    ended the worker, if anything did."""
    project, run_log = place.project.name, place.run_log

    def step(what: str, call: Callable[[], None]) -> None:
        try:
            call()
        except Exception:
            extra = {"project": project, "run_id": active.run_id}
            logger.exception("at the end of a run: cannot %s", what, extra=extra)

    def states() -> None:
        merged = place.run.id if ending.kind is EndKind.DONE and failed is not None else None
        with loop._mutex:
            reason = standing.unfinished(failed)
            closed = standing.put_right(loop, project, run_log, reason, merged=merged)
        for run in closed:
            logger.error("a run didn't end", extra={"run_id": run.id, "reason": reason})
        if failed is not None and all(run.status is RunStatus.DONE for run in closed):
            why = f"SpoolHQ couldn't go on with this run: {standing.error_text(failed)}"
            record_phase(run_log, active.run_id, "stopped", why)

    def summary() -> None:
        if active.session is not None:
            active.session.finish(place, ending)

    keep = False

    def look() -> None:
        nonlocal keep
        keep = run_log.get_run(active.run_id).status is RunStatus.PAUSED

    if not active.flags.stop.is_set():  # else the next start marks the run interrupted
        step("put the states right", states)
    step("write the summary", summary)
    step("read the run", look)
    step("release the project", lambda: loop._release(project, active, keep=keep))
    if keep and active.waits:
        step("go on after the confirmation", lambda: confirming.go_on(loop, project))
        if active.flags.cancel.is_set() and not active.flags.stop.is_set():
            # Asked for before the pause.
            step("cancel the paused run", lambda: _cancel(loop, project, active.run_id))


def _cancel(loop: "RunLoop", project: str, run_id: int) -> None:
    loop.cancel(project, run_id)

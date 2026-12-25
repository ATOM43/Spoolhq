"""Cancelling every working run before the daemon exits (``POST /api/shutdown``)."""

from collections.abc import Iterable

from spoolhq.services.runloop.loop import RunLoop
from spoolhq.services.runloop.model import RunLoopError
from spoolhq.services.runs import Run

CANCEL_WAIT_S = 10.0
"""How long each run's worker gets to stop its agent and remove the worktree; the app
force-kills the daemon 15 s after asking."""


def cancel_all(loop: RunLoop, projects: Iterable[str], wait_s: float = CANCEL_WAIT_S) -> list[Run]:
    """Cancel each project's working run like Cancel does (run ``cancelled``, worktree
    removed, ticket back to ``ready``) and wait for its worker to finish. A paused run
    stays paused; the next daemon takes it back (``restore.restore_paused``)."""
    cancelled = []
    for project in projects:
        try:
            with loop._mutex:  # so a run that pauses meanwhile isn't cancelled
                if not loop.current(project).working:
                    continue
                run_id = loop.cancel(project).id
        except RunLoopError:
            continue  # a broken or vanished project has no run to cancel
        loop.wait(project, wait_s)
        cancelled.append(loop._registry.get(project).run_log.get_run(run_id))
    return cancelled

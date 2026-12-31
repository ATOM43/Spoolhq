"""One run per project: ``<workspace>/.spoolhq/run.lock``.

The same OS lock as the daemon's single-instance lock (``core/daemon_lock.py``), held
by the worker thread while it works. The run loop also checks its own record of active
runs, which names the ticket and run, and covers a paused run that holds no thread.
"""

from pathlib import Path

from spoolhq.core.daemon_lock import DaemonLock, LockHeld, acquire_lock, holder
from spoolhq.services.projects import run_data_dir
from spoolhq.services.runloop.model import NotFoundError, RunActiveError, RunLoopError
from spoolhq.services.runs import RunRegistry

RUN_LOCK = ".spoolhq/run.lock"


def active_message(project: str, detail: str) -> str:
    return f"a run is already active in '{project}' ({detail})"


def refuse_deleted(registry: RunRegistry, project: str, projects_dir: Path) -> None:
    """RunLoopError once ``project`` is held (``RunRegistry.hold``), or is gone. Whatever
    starts work calls it under the lock it records that work with, which the deletion takes
    to look for it."""
    if why := registry.why_held(project):
        raise RunLoopError(f"Nothing can start in '{project}': {why}")
    if not run_data_dir(project, projects_dir).is_dir():
        raise NotFoundError(f"no project '{project}'")


def take_run_lock(workspace: Path, project: str) -> DaemonLock:
    """Take the project's run lock; RunActiveError if another holder has it."""
    try:
        return acquire_lock(workspace / RUN_LOCK)
    except LockHeld as exc:
        raise RunActiveError(active_message(project, holder(exc.pid))) from None

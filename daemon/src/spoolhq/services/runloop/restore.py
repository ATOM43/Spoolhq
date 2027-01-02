"""The runs that wait to be resumed: which one a resume continues, and taking a paused
one back as its project's active run after a restart.

Like ``approval.py`` and ``roles.py``, the functions use the run loop's own helpers.
Callers hold the loop's lock, except those of ``restore_paused``, ``catch_up`` and
``pause_again``. See
``docs/run-loop.md#paused-blocked-cancelled-interrupted``.
"""

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from spoolhq.services.projects import Project
from spoolhq.services.runloop import confirming, delivered, inputs, outage, pausing, standing
from spoolhq.services.runloop.model import (
    Active,
    EndKind,
    Flags,
    NotFoundError,
    RunLoopError,
    user_errors,
)
from spoolhq.services.runloop.queue import stored_mode
from spoolhq.services.runloop.unattended import RESUMABLE
from spoolhq.services.runs import Run, RunKind, RunLog, RunStatus

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop

logger = logging.getLogger(__name__)


def waiting(loop: "RunLoop", project: str, run_log: RunLog) -> list[Run]:
    """The paused and interrupted runs, newest first: each its ticket's latest, with the
    ticket still ``running`` (a discarded one is ``ready``)."""
    latest: dict[str, Run] = {}
    for run in run_log.list_runs(limit=100_000):
        if run.kind is RunKind.TICKET:
            latest.setdefault(run.ticket_id, run)
    held = [run for run in latest.values() if run.status in RESUMABLE]
    if not held:
        return []
    statuses = {t.id: t.meta.status for t in loop._listing(project).tickets}
    # A ticket file that doesn't load counts: resuming its run then says what is wrong.
    return [run for run in held if statuses.get(run.ticket_id, "running") == "running"]


def to_resume(loop: "RunLoop", project: str, run_log: RunLog, run_id: int | None) -> Run:
    """Run ``run_id`` if it waits; without an id, the active run, else the newest waiting."""
    active = loop._active.get(project)
    if active is not None and run_id in (None, active.run_id):
        return run_log.get_run(active.run_id)
    with user_errors():
        for run in waiting(loop, project, run_log):
            if run_id in (None, run.id):
                return run
    if run_id is not None:
        raise NotFoundError(f"run {run_id} is not the run to resume in '{project}'")
    raise RunLoopError(f"nothing to resume in '{project}'")


def catch_up(loop: "RunLoop", settings: Project, run_id: int | None) -> str | None:
    """For a run to resume that never started: ``delivered.catch_up_plan``, which waits for the
    network, so before the resume takes the lock."""
    run_log = loop._registry.get(settings.name).run_log
    with loop._mutex, user_errors():
        run = to_resume(loop, settings.name, run_log, run_id)
        if run.status is not RunStatus.PAUSED or not inputs.never_started(
            loop, settings, run_log, run
        ):
            return None
    behind = delivered.catch_up_plan(settings)
    if behind is None and settings.plan == "repository":
        outage.over(run_log, run.id, "github")
    return behind


def pause_again(loop: "RunLoop", project: str, run_id: int | None, away: outage.OutageError) -> Run:
    """The project's paused run, whose resume met an outage: it waits for its next try, or its
    ticket is blocked. OutageError when it isn't the one that waits any more."""
    run_log = loop._registry.get(project).run_log
    with loop._mutex:
        active = loop._active.get(project)
        if active is None or active.thread is not None or run_id not in (None, active.run_id):
            raise away
        ending = outage.ending(run_log, active.run_id, away, loop.clock())
        where = (project, run_log, active.run_id, active.ticket_id)
        run = pausing.record(loop, *where, ending)
        if ending.kind is EndKind.BLOCKED:
            take_next(loop, project)
        return run


def refuse_waiting(loop: "RunLoop", project: str, run_log: RunLog, ticket_id: str) -> None:
    """RunLoopError when ``ticket_id`` can't start because its run waits to be resumed."""
    with user_errors():
        found = [r for r in waiting(loop, project, run_log) if r.ticket_id == ticket_id]
    for run in found:
        how = "is paused" if run.status is RunStatus.PAUSED else "was interrupted"
        raise RunLoopError(f"{ticket_id}'s run {how}. Resume it, or discard it")


def take_next(loop: "RunLoop", project: str) -> None:
    """Let go of the project's active run and make its newest paused one, if any, the
    active run: no thread, and its timer scheduled when it has a ``reset_at``."""
    loop.timer.cancel(project)
    loop._active.pop(project, None)
    if why := loop._registry.why_held(project):
        logger.warning("not restoring a run: %s", why, extra={"project": project})
        return
    try:
        runs = waiting(loop, project, loop._registry.get(project).run_log)
        run = next((run for run in runs if run.status is RunStatus.PAUSED), None)
        mode = (stored_mode(loop._registry.get(project).run_log, run) if run else None) or "ticket"
    except Exception:  # one broken project never stops the startup or a worker's end
        logger.exception("cannot restore the paused run", extra={"project": project})
        return
    if run is None:
        return
    # No session: resuming loads the stored one (``Session.load``).
    loop._active[project] = Active(run.ticket_id, run.id, Flags(), mode=mode)
    if run.reset_at is not None:
        loop.timer.schedule(project, datetime.fromisoformat(run.reset_at))


def restore_paused(loop: "RunLoop") -> None:
    """At startup, after recovery and before anything can start a run: every project's
    paused run is active again, as it was in the daemon before."""
    for project in loop._registry.projects:
        with loop._mutex:
            try:  # a stop between the two left the ticket behind its run
                standing.fit_tickets(loop, project, loop._registry.get(project).run_log)
            except Exception:  # one broken project never stops the startup
                logger.exception("cannot check the tickets", extra={"project": project})
            take_next(loop, project)
            confirming.go_on(loop, project)  # confirmed while SpoolHQ was stopped
            if (active := loop._active.get(project)) is not None:
                extra = {"project": project, "run_id": active.run_id}
                logger.info("paused run restored", extra=extra)

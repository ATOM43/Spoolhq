"""A run that meets commands from the repository nobody has confirmed (T139): it pauses
before the next ticket, and an unattended one goes on by itself after the confirmation.

Like ``approval.py``, the functions use the run loop's own helpers. See
``docs/run-loop.md#commands-that-arent-confirmed``.
"""

from typing import TYPE_CHECKING

from spoolhq.services.projects import (
    NOT_CONFIRMED,
    NotConfirmed,
    Project,
    ProjectError,
    settings_to_run,
)
from spoolhq.services.runloop import pausing, queue, starting
from spoolhq.services.runloop.model import Active, RunPlace, record_phase
from spoolhq.services.runloop.outage import OutageError
from spoolhq.services.runloop.resume import RESUME_DELAY
from spoolhq.services.runs import RunStatus, load_session
from spoolhq.services.tickets import Ticket

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop
    from spoolhq.services.runloop.unattended import Session


def next_settings(loop: "RunLoop", settings: Project) -> Project | None:
    """The settings for a run's next ticket: with the plan in the repository, what it says
    now. None when that isn't confirmed; ProjectError when it can't be loaded."""
    if settings.plan == "machine":
        return settings
    try:
        return settings_to_run(settings.name, projects_dir=loop.projects_dir)
    except NotConfirmed:
        return None


def pause_before(
    loop: "RunLoop",
    active: Active,
    ctx: RunPlace,
    session: "Session | None",
    ticket: Ticket,
    away: OutageError | None = None,
) -> None:
    """Pause the run before ``ticket``, for the confirmation or while the network is ``away``
    (T158). The ticket gets a run row of its own but no worktree and no
    attempt, so a restart finds it like any paused run. Expects the loop's lock."""
    project, log = ctx.project, ctx.run_log
    if ticket.meta.status == "blocked":  # from the unblock queue
        run = log.reopen_run(queue.leave_with_note(log, ticket.id).id)
        loop._ticket_status(project.name, ticket.id, "running")
    else:
        run = starting.open_run(loop, project, log, ticket, active.mode)
    active.ticket_id, active.run_id = ticket.id, run.id
    if away is not None:
        pausing.hold(loop, project.name, active, away)
        return
    text = f"{ticket.id} · paused · {NOT_CONFIRMED}"
    record_phase(log, run.id, "paused", text, mode=active.mode)
    log.set_run_status(run.id, RunStatus.PAUSED, NOT_CONFIRMED)
    if session is not None:
        session.save(log, run.id)
    active.waits = True


def go_on(loop: "RunLoop", project: str) -> None:
    """Resume the project's unattended run, soon and on the timer's thread, if it waited only
    for a confirmation that is there now. Anything else waits for the user as before."""
    with loop._mutex:
        active = loop._active.get(project)
        if active is None or active.thread is not None:
            return
        log = loop._registry.get(project).run_log
        run = log.get_run(active.run_id)
        if run.reason != NOT_CONFIRMED or load_session(log, run.id) is None:
            return
        try:
            settings_to_run(project, projects_dir=loop.projects_dir)
        except ProjectError:
            return
        loop.timer.schedule(project, loop.clock() - RESUME_DELAY)

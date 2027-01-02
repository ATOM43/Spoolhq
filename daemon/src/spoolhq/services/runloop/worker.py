"""The worker of a project's active run: it drives one ticket after another, records how
each ended, and takes the next one while the run goes on (``run all``, the unblock queue).

Like ``approval.py``, the functions use the run loop's own helpers. ``RunLoop._spawn`` starts
``work`` in a thread. See ``docs/run-loop.md#run-all``.
"""

import logging
from typing import TYPE_CHECKING

from spoolhq.services.projects import ProjectError
from spoolhq.services.runloop import (
    confirming,
    delivered,
    finishing,
    inputs,
    kept,
    pausing,
    queue,
    roles,
    starting,
)
from spoolhq.services.runloop.crash import internal_error
from spoolhq.services.runloop.model import (
    Active,
    Begin,
    Beginning,
    Ending,
    EndKind,
    RunContext,
    RunLoopError,
    RunPlace,
    user_errors,
)
from spoolhq.services.runloop.outage import OutageError
from spoolhq.services.runloop.resolver import drive_ticket
from spoolhq.services.runloop.unattended import Session, carries_on
from spoolhq.services.runs import AttemptKind, RunStatus
from spoolhq.services.tickets import Ticket

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop

logger = logging.getLogger(__name__)


NO_ENDING = Ending(EndKind.STOPPED)


def work(
    loop: "RunLoop", active: Active, place: RunPlace, begin: Begin, kind: AttemptKind | None
) -> None:
    """Everything a run does, from ``place`` on. However it ends, ``finishing.finish`` has the
    last word, so nothing that can fail comes before the ``try``."""
    project, session = place.project.name, active.session
    ending, failed = NO_ENDING, None
    try:
        if session is not None:
            session.begin(place)
        while True:
            try:
                ctx = begin if isinstance(begin, RunContext) else begin.make()
            except OutageError as exc:
                pausing.hold(loop, project, active, exc)
                break
            except RunLoopError as exc:  # held or blocked: recorded on the run and the ticket
                place = begin.place if isinstance(begin, Beginning) else place
                ending = Ending(EndKind.BLOCKED, str(exc))
                active.not_again.add(active.ticket_id)
                if session is None or active.flags.cancel.is_set():
                    break
            except Exception as exc:
                logger.exception("the ticket can't start", extra={"run_id": active.run_id})
                pausing.broken(loop, project, active, exc)
                break  # SpoolHQ is broken, so no other ticket starts either
            else:
                place, ctx.flags = ctx, active.flags
                ctx.ceiling = session.watch(ctx) if session is not None else None
                try:
                    ending = drive_ticket(ctx, kind)
                except Exception as exc:
                    logger.exception("the run failed", extra={"run_id": ctx.run.id})
                    ending = internal_error(ctx, exc)
                    _end(loop, ctx, ending)
                    break
                _end(loop, ctx, ending)
                if not carries_on(ending, session):
                    break
            if not active.goes_on() or active.flags.stop.is_set():
                break
            with user_errors():
                following = _following(loop, active, place, session)
            if following is None:
                break
            begin, kind = following
    except Exception as exc:
        logger.exception("the run loop failed", extra={"project": project})
        failed = exc
    finally:
        finishing.finish(loop, active, place, ending, failed)


def _following(
    loop: "RunLoop", active: Active, place: RunPlace, session: Session | None
) -> tuple[Begin, AttemptKind] | None:
    """The next ticket, queued ones first, ready to be started; None when the run ends. A
    queued ticket that can't go on ends an attended run, like one that blocks. The settings
    are read again for each ticket of a plan in the repository."""
    settings, run_log = place.project, place.run_log
    while True:
        first = _peek(loop, active, place)
        if first is None:
            return None
        away = behind = None
        try:
            if roles.stops_before(loop, place, session, first.id):
                return None
            behind = delivered.catch_up_plan(settings)
        except OutageError as exc:
            stale = delivered.NOT_FRESH.format(ticket=first.id, error=exc.error)
            away = exc.saying(stale if exc.source == "github" else exc.error)
        try:
            fresh = confirming.next_settings(loop, settings)
        except ProjectError as exc:
            roles.stop_before(place, session, first.id, str(exc))
            return None
        settings = fresh or settings
        where = (settings, place.workspace, run_log)
        begin: Begin
        with loop._mutex:
            # The queue may have changed during the checks, and someone may have delivered one.
            ticket = _peek(loop, active, place)
            if ticket is None:
                return None
            if away is not None or fresh is None:
                confirming.pause_before(loop, active, place, session, ticket, away)
                return None
            if ticket.meta.status == "blocked":
                try:
                    run, begin, kind = queue.take(loop, *where, ticket.id, active.mode, behind)
                except RunLoopError as exc:
                    extra = {"project": settings.name, "error": str(exc)}
                    logger.warning("cannot unblock %s", ticket.id, extra=extra)
                    if session is None:
                        return None
                    continue
            elif behind is not None:
                stale = delivered.NOT_FRESH.format(ticket=ticket.id, error=behind)
                inputs.block(loop, settings, run_log, ticket, active.mode, stale)
                return None
            elif gone := delivered.merge_gone(settings, ticket.id):
                roles.stop_before(place, session, ticket.id, gone)
                return None
            elif why := inputs.not_ready(settings, ticket):
                inputs.block(loop, settings, run_log, ticket, active.mode, why)
                if session is None:
                    return None
                continue
            else:
                run = starting.open_run(loop, settings, run_log, ticket, active.mode)
                begin, kind = starting.beginning(loop, *where, ticket, run), AttemptKind.INITIAL
            active.ticket_id, active.run_id = ticket.id, run.id
        return begin, kind


def _peek(loop: "RunLoop", active: Active, place: RunPlace) -> Ticket | None:
    with loop._mutex:
        ticket = queue.next_ticket(loop, place.project.name, place.run_log, active.mode)
        active.ending = ticket is None  # from here on nobody may add to the queue
        return ticket


def _end(loop: "RunLoop", ctx: RunContext, ending: Ending) -> None:
    """Record how the run ended, then clean up. The run comes first and its ticket follows,
    which a restart makes up for (``restore.restore_paused``); only what the worktree of a
    cancelled run holds is kept in git before, or a restart could delete it."""
    tid, log, run_id, project = ctx.ticket_id, ctx.run_log, ctx.run.id, ctx.project.name
    kind, manager, tree = ending.kind, ctx.worktrees, ctx.worktree
    if kind is EndKind.DONE:
        cleaned = ctx.run.status is RunStatus.DONE  # the integrator closed it
        if not cleaned:
            ctx.run = log.set_run_status(run_id, RunStatus.DONE)
        loop._ticket_status(project, tid, "done")
        ctx.phase("done", f"{tid} · done")
        if not cleaned:
            kept.remove(log, manager, run_id, tree)
        kept.forget(log, ctx.project.repo_path, tid)
    elif kind is EndKind.HELD:
        ctx.run = log.set_run_status(run_id, RunStatus.AWAITING_APPROVAL, ending.reason)
        loop._ticket_status(project, tid, "awaiting_approval")
    elif kind in (EndKind.BLOCKED, EndKind.PAUSED):
        ctx.run = pausing.record(loop, project, log, run_id, tid, ending)
    elif kind is EndKind.CANCELLED:
        not_kept = kept.try_keep(log, manager, run_id, tree)
        ctx.run = log.set_run_status(run_id, RunStatus.CANCELLED, "cancelled by the user")
        loop._ticket_status(project, tid, "ready")
        ctx.phase("cancelled", f"{tid} · cancelled")
        kept.remove(log, manager, run_id, tree, not_kept)
    # STOPPED: the daemon is shutting down; startup recovery marks it interrupted.

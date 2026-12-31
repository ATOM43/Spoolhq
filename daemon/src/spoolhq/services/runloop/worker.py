"""The worker of a project's active run: it drives one ticket after another, records how
each ended, and takes the next one while the run goes on (``run all``, the unblock queue).

Like ``approval.py``, the functions use the run loop's own helpers. ``RunLoop._spawn`` starts
``work`` in a thread. See ``docs/run-loop.md#run-all``.
"""

import logging
from functools import partial
from typing import TYPE_CHECKING

from spoolhq.services.projects import ProjectError
from spoolhq.services.runloop import confirming, delivered, inputs, kept, pausing, queue, roles
from spoolhq.services.runloop.crash import internal_error
from spoolhq.services.runloop.model import (
    Active,
    Ending,
    EndKind,
    RunContext,
    RunLoopError,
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
Begin = RunContext | partial[RunContext]
"""A run's context, or the call that makes it (``RunLoop._begin``) in the worker."""


def work(
    loop: "RunLoop", active: Active, project: str, ctx: Begin, kind: AttemptKind | None
) -> None:
    ending, session = Ending(EndKind.STOPPED), active.session
    try:
        if not isinstance(ctx, RunContext):
            try:
                ctx = ctx()
            except OutageError as exc:
                pausing.hold(loop, project, active, exc)
                return
            except RunLoopError:
                return  # held or blocked: recorded on the run and the ticket
        ctx.flags = active.flags
        if session is not None:
            session.begin(ctx)
        while True:
            ctx.ceiling = session.watch(ctx) if session is not None else None
            try:
                ending = drive_ticket(ctx, kind)
            except Exception as exc:
                logger.exception("the run failed", extra={"run_id": ctx.run.id})
                ending = internal_error(ctx, exc)
                _end(loop, ctx, ending)
                break  # SpoolHQ is broken, so no other ticket starts either
            _end(loop, ctx, ending)
            if (
                not active.goes_on()
                or not carries_on(ending, session)
                or active.flags.stop.is_set()
            ):
                break
            with user_errors():
                following = _following(loop, active, ctx, session)
            if following is None:
                break
            ctx, kind = following
    except Exception:
        logger.exception("the run loop failed", extra={"project": project})
    finally:
        if session is not None and isinstance(ctx, RunContext):
            session.finish(ctx, ending)
        loop._release(project, active, keep=ending.kind is EndKind.PAUSED or active.waits)
        if active.waits:
            confirming.go_on(loop, project)  # confirmed while the run was stopping
            if active.flags.cancel.is_set() and not active.flags.stop.is_set():
                loop.cancel(project, active.run_id)  # asked for before the pause


def _following(
    loop: "RunLoop", active: Active, ctx: RunContext, session: Session | None
) -> tuple[RunContext, AttemptKind] | None:
    """The next ticket, queued ones first, ready to be driven; None when the run ends. A
    queued ticket that can't go on ends an attended run, like one that blocks. The settings
    are read again for each ticket of a plan in the repository."""
    settings, run_log = ctx.project, ctx.run_log
    while True:
        first = _peek(loop, active, ctx)
        if first is None:
            return None
        away = behind = None
        try:
            if roles.stops_before(loop, ctx, session, first.id):
                return None
            behind = delivered.catch_up_plan(settings)
        except OutageError as exc:
            stale = delivered.NOT_FRESH.format(ticket=first.id, error=exc.error)
            away = exc.saying(stale if exc.source == "github" else exc.error)
        try:
            fresh = confirming.next_settings(loop, settings)
        except ProjectError as exc:
            roles.stop_before(ctx, session, first.id, str(exc))
            return None
        settings = fresh or settings
        where = (settings, ctx.workspace, run_log)
        with loop._mutex:
            # The queue may have changed during the checks, and someone may have delivered one.
            ticket = _peek(loop, active, ctx)
            if ticket is None:
                return None
            if away is not None or fresh is None:
                confirming.pause_before(loop, active, ctx, session, ticket, away)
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
                roles.stop_before(ctx, session, ticket.id, gone)
                return None
            elif why := inputs.not_ready(settings, ticket):
                inputs.block(loop, settings, run_log, ticket, active.mode, why)
                if session is None:
                    return None
                continue
            else:
                run, kind = loop._open(settings, run_log, ticket, active.mode), AttemptKind.INITIAL
                begin = partial(loop._begin, *where, ticket, run, active.mode)
            active.ticket_id, active.run_id = ticket.id, run.id
        try:
            found = begin if isinstance(begin, RunContext) else begin()
        except OutageError as exc:
            pausing.hold(loop, settings.name, active, exc)
            return None
        found.flags = active.flags
        return found, kind


def _peek(loop: "RunLoop", active: Active, ctx: RunContext) -> Ticket | None:
    with loop._mutex:
        ticket = queue.next_ticket(loop, ctx.project.name, ctx.run_log, active.mode)
        active.ending = ticket is None  # from here on nobody may add to the queue
        return ticket


def _end(loop: "RunLoop", ctx: RunContext, ending: Ending) -> None:
    """Record how the run ended and move the ticket and worktree to match."""
    tid, log, run_id, project = ctx.ticket_id, ctx.run_log, ctx.run.id, ctx.project.name
    kind = ending.kind
    try:
        if kind is EndKind.DONE:
            ctx.worktrees.teardown(ctx.worktree)
            loop._ticket_status(project, tid, "done")
            if ctx.run.status is not RunStatus.DONE:  # the integrator may have closed it
                ctx.run = log.set_run_status(run_id, RunStatus.DONE)
            ctx.phase("done", f"{tid} · done")
            kept.forget(log, ctx.project.repo_path, tid)
        elif kind is EndKind.HELD:
            loop._ticket_status(project, tid, "awaiting_approval")
            ctx.run = log.set_run_status(run_id, RunStatus.AWAITING_APPROVAL, ending.reason)
        elif kind in (EndKind.BLOCKED, EndKind.PAUSED):
            ctx.run = pausing.record(loop, project, log, run_id, tid, ending)
        elif kind is EndKind.CANCELLED:
            kept.keep(log, ctx.worktrees, tid, run_id, "cancelled", ctx.worktree.branch)
            ctx.worktrees.teardown(ctx.worktree)
            ctx.run = log.set_run_status(run_id, RunStatus.CANCELLED, "cancelled by the user")
            loop._ticket_status(project, tid, "ready")
            ctx.phase("cancelled", f"{tid} · cancelled")
        # STOPPED: the daemon is shutting down; startup recovery marks it interrupted.
    except Exception:
        logger.exception("cannot record the end of the run", extra={"run_id": run_id})

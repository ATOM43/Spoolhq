"""How a ticket's run starts: its row, its acceptance cases and its worktree, or the worktree it
has already.

Like ``approval.py``, the functions use the run loop's own helpers. See
``docs/run-loop.md#the-state-machine``.
"""

from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from spoolhq.services.git import GitError, Worktree, WorktreeManager
from spoolhq.services.projects import Project
from spoolhq.services.runloop import kept, sandbox
from spoolhq.services.runloop.acceptance import prepare_cases
from spoolhq.services.runloop.integrator import Integrator
from spoolhq.services.runloop.model import (
    Agents,
    Beginning,
    Flags,
    Mode,
    RunContext,
    RunLoopError,
    RunPlace,
    WorktreeGoneError,
    record_phase,
    record_step,
    user_errors,
)
from spoolhq.services.runloop.resolver import as_judged
from spoolhq.services.runs import Run, RunLog, RunStatus
from spoolhq.services.tickets import Ticket, load_ticket

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop


def _context(
    loop: "RunLoop",
    place: RunPlace,
    ticket: Ticket,
    manager: WorktreeManager,
    worktree: Worktree,
    integrator: Integrator | None = None,
) -> RunContext:
    settings, run_log, run = place.project, place.run_log, place.run
    return RunContext(
        project=settings,
        workspace=place.workspace,
        projects_dir=loop.projects_dir,
        home=loop.home,
        ticket=as_judged(ticket, settings, settings.repo_path, run_log, run.id),
        run=run,
        run_log=run_log,
        worktrees=manager,
        worktree=worktree,
        agents=loop.agents or Agents.for_project(settings.agents),
        integrator=integrator or loop.integrator,
        gates=loop.gates,
        sandbox=sandbox.gate_sandbox(settings, loop.home),
        flags=Flags(),
        clock=loop.clock,
    )


def open_run(
    loop: "RunLoop", settings: Project, run_log: RunLog, ticket: Ticket, mode: Mode
) -> Run:
    """Ticket → running and a new run row."""
    loop._ticket_status(settings.name, ticket.id, "running")
    try:
        run = run_log.start_run(ticket.id)
    except BaseException:
        loop._ticket_status(settings.name, ticket.id, ticket.meta.status)
        raise
    text = f"{ticket.id} · {ticket.meta.title} · run {run.id}"
    record_phase(run_log, run.id, "picked", text, mode=mode)
    return run


def beginning(
    loop: "RunLoop", settings: Project, workspace: Path, run_log: RunLog, ticket: Ticket, run: Run
) -> Beginning:
    """``run``'s start from the beginning, still to be made: ``begin``."""
    place = RunPlace(settings, workspace, loop.projects_dir, run, run_log)
    return Beginning(place, partial(begin, loop, place, ticket))


def begin(loop: "RunLoop", place: RunPlace, ticket: Ticket) -> RunContext:
    """The ticket's acceptance cases on main, then its worktree. RunLoopError when it is held or
    blocked instead, which the run and the ticket say then."""
    settings, run_log, run = place.project, place.run_log, place.run
    project, tid = settings.name, ticket.id
    args = (settings, place.workspace, run_log, run, ticket, loop.agents, loop.home)
    if reason := prepare_cases(*args, projects_dir=loop.projects_dir):
        raise RunLoopError(reason)
    manager = loop._manager(settings)
    try:
        kept.clear_left(run_log, manager, run)
        record_step(run_log, run.id, "worktree", "running")
        worktree = manager.create(tid, ticket.meta.title, run.id)
    except (GitError, OSError) as exc:
        record_step(run_log, run.id, "worktree", "failed")
        reason = f"cannot create the worktree: {exc}"
        record_phase(run_log, run.id, "blocked", f"{tid} · blocked · {reason}")
        run_log.set_run_status(run.id, RunStatus.BLOCKED, reason)
        loop._ticket_status(project, tid, "blocked")
        raise RunLoopError(reason) from exc
    try:
        ctx = _context(loop, place, ticket, manager, worktree)
        ctx.phase("worktree", f"{tid} · worktree · {worktree.path}")
        if worktree.plan_stays:
            why = "the repository uses sparse checkout itself, so .spoolhq/ stays in the worktree"
            ctx.phase("worktree", f"{tid} · worktree · {why}")
        record_step(run_log, run.id, "worktree", "passed")
    except BaseException:  # the next try starts from the beginning
        kept.remove(run_log, manager, run.id, worktree)
        raise
    return ctx


def begin_now(beginning: Beginning) -> RunContext | Beginning:
    """``beginning`` made before the worker starts, so that a start by hand is refused with the
    reason. An unexpected error is raised again in the worker, which pauses the run."""
    try:
        return beginning.make()
    except RunLoopError:
        raise
    except Exception as exc:
        return Beginning(beginning.place, partial(_fail, exc))


def _fail(exc: Exception) -> RunContext:
    raise exc


def reopen(
    loop: "RunLoop",
    settings: Project,
    workspace: Path,
    run_log: RunLog,
    found: Run,
    integrator: Integrator | None = None,
) -> RunContext:
    """``found`` running again in its kept worktree, its ticket too; WorktreeGoneError,
    with both blocked, when there is none."""
    project = settings.name
    with user_errors():
        ticket = load_ticket(project, found.ticket_id, projects_dir=loop.projects_dir)
        manager = loop._manager(settings)
        worktree = manager.resume(ticket.id)
        if found.status in (RunStatus.INTERRUPTED, RunStatus.BLOCKED):
            run = run_log.reopen_run(found.id)
        else:
            run = run_log.set_run_status(found.id, RunStatus.RUNNING)
        if found.status in (RunStatus.AWAITING_APPROVAL, RunStatus.BLOCKED):
            loop._ticket_status(project, ticket.id, "running")
        if worktree is None:
            reason = (
                f"the worktree of {ticket.id} is gone; "
                f"discard it with `spool run discard {ticket.id}`"
            )
            run_log.set_run_status(found.id, RunStatus.BLOCKED, reason)
            loop._ticket_status(project, ticket.id, "blocked")
            raise WorktreeGoneError(reason)
        place = RunPlace(settings, workspace, loop.projects_dir, run, run_log)
        return _context(loop, place, ticket, manager, worktree, integrator)

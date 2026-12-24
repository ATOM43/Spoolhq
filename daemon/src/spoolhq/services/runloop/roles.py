"""Checking that every role's agent (T79) and the gate sandbox (T118) can run: before a
run starts, resumes or is unblocked, before each next ticket of ``run all``, and when a
scheduled resume comes due.

Fixed agents (tests, the dev fake runner) aren't checked. Like ``approval.py``, the
functions use the run loop's own helpers. See ``docs/run-loop.md#every-role-is-checked``.
"""

import logging
from typing import TYPE_CHECKING

from spoolhq.services.endpoints.resolve import first_problem
from spoolhq.services.projects import Project, project_dir
from spoolhq.services.runloop import sandbox
from spoolhq.services.runloop.model import RunContext, RunLoopError, record_phase
from spoolhq.services.runs import Run, RunKind, RunLog, RunStatus
from spoolhq.services.tickets import load_ticket

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop
    from spoolhq.services.runloop.unattended import Session

logger = logging.getLogger(__name__)


def problem(loop: "RunLoop", settings: Project) -> str | None:
    """Why a run can't go on: a role's agent, or the sandbox its commands run in (T118)."""
    if loop.agents is None and (
        reason := first_problem(settings.agents, loop.home, loop.worktrees_dir)
    ):
        return reason
    return sandbox.gate_sandbox(settings, loop.home).problem(settings.repo_path)


def check(loop: "RunLoop", settings: Project) -> None:
    """RunLoopError naming the first role that can't run, or the sandbox;
    call it before changing anything
    and outside the loop's lock, since it asks each CLI for its version and login."""
    if reason := problem(loop, settings):
        raise RunLoopError(reason)


def stops_before(
    loop: "RunLoop", ctx: RunContext, session: "Session | None", ticket_id: str
) -> bool:
    """Whether ``run all`` stops before ``ticket_id``, which stays ``ready``. The last run,
    ``ctx``'s, gets a phase line, and the unattended summary the reason."""
    reason = problem(loop, ctx.project)
    if reason is None:
        return False
    ctx.phase("stopped", f"{ticket_id} · not started · {reason}. Fix it, then run again")
    if session is not None:
        session.not_started = (ticket_id, reason)
    return True


def auto_resume(loop: "RunLoop", project: str) -> None:
    """A scheduled resume. A refused one shows on the run, which stays ``paused`` and waits
    for a person."""
    try:
        loop.resume(project)
    except RunLoopError as exc:
        logger.warning("cannot resume the run", extra={"project": project, "error": str(exc)})
        with loop._mutex:
            active = loop._active.get(project)
            if active is None or active.thread is not None:
                return  # cancelled or resumed by a person meanwhile
            # Not loop._project: a project.yaml that can't be read may be the refusal.
            run_log = loop._registry.open(project_dir(project, loop.projects_dir)).run_log
            if run_log.get_run(active.run_id).status is not RunStatus.PAUSED:
                return
            text = f"{active.ticket_id} · paused · the scheduled resume was refused: {exc}"
            record_phase(run_log, active.run_id, "paused", text)
            run_log.set_run_status(active.run_id, RunStatus.PAUSED, str(exc))


def resumable(loop: "RunLoop", project: str, run_log: RunLog) -> Run | None:
    """The newest paused or interrupted run whose ticket is still running."""
    seen: set[str] = set()
    for run in run_log.list_runs(limit=200):
        if run.kind is not RunKind.TICKET or run.ticket_id in seen:
            continue
        seen.add(run.ticket_id)
        if run.status not in (RunStatus.PAUSED, RunStatus.INTERRUPTED):
            continue
        ticket = load_ticket(project, run.ticket_id, projects_dir=loop.projects_dir)
        if ticket.meta.status == "running":
            return run
    return None

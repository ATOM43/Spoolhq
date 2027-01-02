"""Checking that every role's agent (T79) and the gate sandbox (T118) can run: before a
run starts, resumes or is unblocked, before each next ticket of ``run all``, and when a
scheduled resume comes due.

Fixed agents (tests, the dev fake runner) aren't checked. Like ``approval.py``, the
functions use the run loop's own helpers. See ``docs/run-loop.md#every-role-is-checked``.
"""

import logging
from typing import TYPE_CHECKING

from spoolhq.services.endpoints.resolve import first_problem
from spoolhq.services.projects import Project, run_data_dir
from spoolhq.services.runloop import outage, restore, sandbox
from spoolhq.services.runloop.model import Agents, RunLoopError, RunPlace, record_phase
from spoolhq.services.runloop.standing import error_text
from spoolhq.services.runs import RunStatus

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop
    from spoolhq.services.runloop.unattended import Session

logger = logging.getLogger(__name__)


class RoleError(RunLoopError):
    """A role's agent can't run."""


def _role_problem(loop: "RunLoop", settings: Project) -> str | None:
    if loop.agents is not None:
        return None
    return first_problem(settings.agents, loop.home, loop.worktrees_dir)


def _away(settings: Project, reason: str) -> outage.OutageError | None:
    """The outage that may be why a role can't run: a login can't be checked without it."""
    return outage.any_provider_lost(Agents.for_project(settings.agents), reason)


def _sandbox_problem(loop: "RunLoop", settings: Project) -> str | None:
    return sandbox.gate_sandbox(settings, loop.home).problem(settings.repo_path)


def check(loop: "RunLoop", settings: Project) -> None:
    """RunLoopError naming the first role that can't run, or the sandbox;
    call it before changing anything
    and outside the loop's lock, since it asks each CLI for its version and login."""
    if reason := _role_problem(loop, settings):
        raise RoleError(reason)
    if reason := _sandbox_problem(loop, settings):
        raise RunLoopError(reason)


def stops_before(loop: "RunLoop", ctx: RunPlace, session: "Session | None", ticket_id: str) -> bool:
    """Whether ``run all`` stops before ``ticket_id``, which stays ``ready``. The last run,
    ``ctx``'s, gets a phase line, and the unattended summary the reason. OutageError when a
    role can't run while its provider is away."""
    reason = _role_problem(loop, ctx.project)
    if reason is not None and (away := _away(ctx.project, reason)):
        raise away
    reason = reason or _sandbox_problem(loop, ctx.project)
    if reason is None:
        return False
    stop_before(ctx, session, ticket_id, reason, ". Fix it, then run again")
    return True


def stop_before(
    ctx: RunPlace, session: "Session | None", ticket_id: str, reason: str, hint: str = ""
) -> None:
    """Say on the last run and in the unattended summary why ``ticket_id`` isn't started."""
    ctx.phase("stopped", f"{ticket_id} · not started · {reason}{hint}")
    if session is not None:
        session.not_started = (ticket_id, reason)


def auto_resume(loop: "RunLoop", project: str) -> None:
    """A scheduled resume. A refused one shows on the run, which stays ``paused`` and waits
    for a person, or for the network when that is why (T158)."""
    with loop._mutex:
        due = loop._active.get(project)
    if due is None or due.thread is not None:
        return
    try:
        try:
            loop.resume(project, due.run_id)  # by id: never an interrupted run instead
        except RoleError as exc:
            if (away := _away(loop._project(project)[0], str(exc))) is None:
                raise
            restore.pause_again(loop, project, due.run_id, away)
    except Exception as exc:
        if isinstance(exc, RunLoopError):
            extra = {"project": project, "error": str(exc)}
            logger.warning("cannot resume the run", extra=extra)
        else:
            logger.exception("cannot resume the run", extra={"project": project})
        with loop._mutex:
            active = loop._active.get(project)
            if active is None or active is not due or active.thread is not None:
                return  # cancelled or resumed by a person meanwhile
            # Not loop._project: a project.yaml that can't be read may be the refusal.
            run_log = loop._registry.open(run_data_dir(project, loop.projects_dir)).run_log
            if run_log.get_run(active.run_id).status is not RunStatus.PAUSED:
                return
            why = (
                str(exc) if isinstance(exc, RunLoopError) else f"internal error: {error_text(exc)}"
            )
            text = f"{active.ticket_id} · paused · the scheduled resume was refused: {why}"
            record_phase(run_log, active.run_id, "paused", text)
            run_log.set_run_status(active.run_id, RunStatus.PAUSED, why)

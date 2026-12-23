"""``RunLoop``: the daemon's runs, one worker thread per active run.

The daemon owns the loop, so a run survives the terminal that started it and can be
paused, resumed or cancelled from another one. One run per project at a time: the
loop's record of active runs (which also covers a paused run with no thread) plus the
project's ``run.lock``. Requests from other threads only set flags; the worker acts on
them between steps. See ``docs/run-loop.md``.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Literal

from spoolhq.services.endpoints.resolve import first_refusal
from spoolhq.services.gates import run_gates
from spoolhq.services.git import GitError, Worktree, WorktreeManager, ensure_clean
from spoolhq.services.git import ensure_no_operation_in_progress as ensure_no_operation
from spoolhq.services.projects import NO_TEST_COMMAND, Project, load_project, project_dir
from spoolhq.services.runloop import approval, details
from spoolhq.services.runloop.acceptance import needs_authoring, prepare_cases
from spoolhq.services.runloop.delivery import Delivery
from spoolhq.services.runloop.integrator import Integrator
from spoolhq.services.runloop.lock import active_message, take_run_lock
from spoolhq.services.runloop.model import (
    Active,
    Agents,
    Current,
    Ending,
    EndKind,
    Flags,
    GatesFn,
    NotFoundError,
    RunActiveError,
    RunContext,
    RunLoopError,
    record_phase,
    record_step,
    user_errors,
)
from spoolhq.services.runloop.resolver import as_judged, drive_ticket, resume_kind
from spoolhq.services.runloop.resume import ResumeTimer
from spoolhq.services.runloop.unattended import Session, carries_on
from spoolhq.services.runs import (
    AttemptKind,
    Run,
    RunKind,
    RunLog,
    RunRegistry,
    RunStatus,
    format_ts,
    utc_now,
)
from spoolhq.services.scheduler import apply_transition, explain_idle, next_ready
from spoolhq.services.tickets import Ticket, list_tickets, load_ticket

logger = logging.getLogger(__name__)
Begin = RunContext | partial[RunContext]
"""A run's context, or the call that makes it (``_begin``) in the worker."""

Mode = Literal["next", "all"]
SHUTDOWN_WAIT_S = 20.0


class RunLoop:
    """Starts, pauses, resumes, cancels and discards runs of the daemon's projects."""

    def __init__(
        self,
        registry: RunRegistry,
        *,
        projects_dir: Path,
        worktrees_dir: Path,
        home: Path,
        agents: Agents | None = None,
        integrator: Integrator | None = None,
        clock: Callable[[], datetime] = utc_now,
        gates: GatesFn = run_gates,
        poll_s: float = 1.0,
    ) -> None:
        self._registry = registry
        self.projects_dir = projects_dir
        self.worktrees_dir = worktrees_dir
        self.home = home
        self.agents = agents
        self.clock = clock
        self.integrator: Integrator = integrator or Delivery(clock=clock)
        self.gates = gates
        self._mutex = threading.RLock()
        self._active: dict[str, Active] = {}
        self.timer = ResumeTimer(clock, self._auto_resume, poll_s=poll_s)

    # --- helpers ----------------------------------------------------------------------

    def _project(self, project: str) -> tuple[Project, Path, RunLog]:
        workspace = project_dir(project, self.projects_dir) if project else Path()
        if not project or not workspace.is_dir():
            raise NotFoundError(f"no project '{project}'")
        with user_errors():
            settings = load_project(project, projects_dir=self.projects_dir)
        return settings, workspace, self._registry.open(workspace).run_log

    def _manager(self, settings: Project) -> WorktreeManager:
        return WorktreeManager(
            settings.repo_path, settings.name, settings.default_branch, self.worktrees_dir
        )

    def _ticket_status(self, project: str, ticket_id: str, status: str) -> None:
        apply_transition(project, ticket_id, status, projects_dir=self.projects_dir)

    def _check_free(self, project: str) -> None:
        active = self._active.get(project)
        if active is not None:
            detail = f"{active.ticket_id}, run {active.run_id}"
            raise RunActiveError(active_message(project, detail))

    def _context(
        self,
        settings: Project,
        workspace: Path,
        run_log: RunLog,
        ticket: Ticket,
        run: Run,
        manager: WorktreeManager,
        worktree: Worktree,
        integrator: Integrator | None = None,
    ) -> RunContext:
        return RunContext(
            project=settings,
            workspace=workspace,
            projects_dir=self.projects_dir,
            home=self.home,
            ticket=as_judged(ticket, settings, worktree.path, run_log, run.id),
            run=run,
            run_log=run_log,
            worktrees=manager,
            worktree=worktree,
            agents=self.agents or Agents.for_project(settings.agents),
            integrator=integrator or self.integrator,
            gates=self.gates,
            flags=Flags(),
            clock=self.clock,
        )

    def _pick(self, project: str, ticket_id: str | None) -> Ticket | None:
        listing = list_tickets(project, projects_dir=self.projects_dir)
        if ticket_id is None:
            return next_ready(listing.tickets)
        ticket = next((t for t in listing.tickets if t.id == ticket_id), None)
        if ticket is None:
            raise NotFoundError(f"ticket {ticket_id} not found in '{project}'")
        if ticket.meta.status != "ready":
            raise RunLoopError(f"{ticket_id} is {ticket.meta.status}, not ready")
        return ticket

    def _open(self, settings: Project, run_log: RunLog, ticket: Ticket) -> Run:
        """Ticket → running and a new run row."""
        self._ticket_status(settings.name, ticket.id, "running")
        run = run_log.start_run(ticket.id)
        record_phase(run_log, run.id, "picked", f"{ticket.id} · {ticket.meta.title} · run {run.id}")
        return run

    def _begin(
        self, settings: Project, workspace: Path, run_log: RunLog, ticket: Ticket, run: Run | None
    ) -> RunContext:
        """A new run row (unless ``run``), the ticket's acceptance cases on main, then its
        worktree."""
        project, tid = settings.name, ticket.id
        run = run or self._open(settings, run_log, ticket)
        args = (settings, workspace, run_log, run, ticket, self.agents, self.home)
        if reason := prepare_cases(*args, projects_dir=self.projects_dir):
            raise RunLoopError(reason)
        manager = self._manager(settings)
        record_step(run_log, run.id, "worktree", "running")
        try:
            worktree = manager.create(tid, ticket.meta.title, run.id)
        except (GitError, OSError) as exc:
            record_step(run_log, run.id, "worktree", "failed")
            reason = f"cannot create the worktree: {exc}"
            record_phase(run_log, run.id, "blocked", f"{tid} · blocked · {reason}")
            run_log.set_run_status(run.id, RunStatus.BLOCKED, reason)
            self._ticket_status(project, tid, "blocked")
            raise RunLoopError(reason) from exc
        ctx = self._context(settings, workspace, run_log, ticket, run, manager, worktree)
        ctx.phase("worktree", f"{tid} · worktree · {worktree.path}")
        record_step(run_log, run.id, "worktree", "passed")
        return ctx

    def _spawn(self, active: Active, ctx: Begin, kind: AttemptKind | None, all_: bool) -> None:
        """``ctx`` may still have to be made, in the worker: a ticket that is written its
        acceptance cases first, which takes an agent."""
        project = ctx.project.name if isinstance(ctx, RunContext) else ctx.args[0].name
        active.thread = threading.Thread(
            target=self._work,
            args=(active, project, ctx, kind, all_),
            name=f"spoolhq-run-{project}",
            daemon=True,
        )
        active.thread.start()

    # --- the worker -------------------------------------------------------------------

    def _work(
        self, active: Active, project: str, ctx: Begin, kind: AttemptKind | None, all_: bool
    ) -> None:
        ending, session = Ending(EndKind.STOPPED), active.session
        try:
            if not isinstance(ctx, RunContext):
                try:
                    ctx = ctx()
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
                    ending = Ending(EndKind.BLOCKED, f"internal error: {exc}")
                self._end(ctx, ending)
                if not all_ or not carries_on(ending, session) or active.flags.stop.is_set():
                    break
                with user_errors():
                    ticket = self._pick(ctx.project.name, None)
                    if ticket is None:
                        break
                    ctx = self._begin(ctx.project, ctx.workspace, ctx.run_log, ticket, None)
                ctx.flags = active.flags
                with self._mutex:
                    active.ticket_id, active.run_id = ticket.id, ctx.run.id
                kind = AttemptKind.INITIAL
        except Exception:
            logger.exception("the run loop failed", extra={"project": project})
        finally:
            if session is not None and isinstance(ctx, RunContext):
                session.finish(ctx, ending)
            self._release(project, active, keep=ending.kind is EndKind.PAUSED)

    def _end(self, ctx: RunContext, ending: Ending) -> None:
        """Record how the run ended and move the ticket and worktree to match."""
        tid, log, run_id, project = ctx.ticket_id, ctx.run_log, ctx.run.id, ctx.project.name
        kind = ending.kind
        try:
            if kind is EndKind.DONE:
                ctx.worktrees.teardown(ctx.worktree)
                self._ticket_status(project, tid, "done")
                if ctx.run.status is not RunStatus.DONE:  # the integrator may have closed it
                    ctx.run = log.set_run_status(run_id, RunStatus.DONE)
                ctx.phase("done", f"{tid} · done")
            elif kind is EndKind.HELD:
                self._ticket_status(project, tid, "awaiting_approval")
                ctx.run = log.set_run_status(run_id, RunStatus.AWAITING_APPROVAL, ending.reason)
            elif kind is EndKind.BLOCKED:
                ctx.phase("blocked", f"{tid} · blocked · {ending.reason}")
                ctx.run = log.set_run_status(run_id, RunStatus.BLOCKED, ending.reason)
                self._ticket_status(project, tid, "blocked")
            elif kind is EndKind.PAUSED:
                text = f"{tid} · paused · {ending.reason}"
                if ending.reset_at is not None:
                    at = self.timer.schedule(project, ending.reset_at)
                    text += f"; resumes at {format_ts(at)}"
                ctx.phase("paused", text)
                ctx.run = log.set_run_status(
                    run_id, RunStatus.PAUSED, ending.reason, reset_at=ending.reset_at
                )
            elif kind is EndKind.CANCELLED:
                ctx.worktrees.teardown(ctx.worktree)
                ctx.run = log.set_run_status(run_id, RunStatus.CANCELLED, "cancelled by the user")
                self._ticket_status(project, tid, "ready")
                ctx.phase("cancelled", f"{tid} · cancelled")
            # STOPPED: the daemon is shutting down; startup recovery marks it interrupted.
        except Exception:
            logger.exception("cannot record the end of the run", extra={"run_id": run_id})

    def _release(self, project: str, active: Active, *, keep: bool) -> None:
        with self._mutex:
            if active.lock is not None:
                active.lock.release()
                active.lock = None
            active.thread = None
            if not keep and self._active.get(project) is active:
                del self._active[project]

    def _auto_resume(self, project: str) -> None:
        try:
            self.resume(project)
        except RunLoopError as exc:
            logger.warning("cannot resume the run", extra={"project": project, "error": str(exc)})

    # --- requests ---------------------------------------------------------------------

    def start(self, project: str, mode: Mode = "next", ticket_id: str | None = None) -> Run:
        """Start a run of ``ticket_id`` or the next ready ticket (``all``: then the next…)."""
        settings, workspace, run_log = self._project(project)
        if settings.commands.test is None:
            raise RunLoopError(NO_TEST_COMMAND)
        if self.agents is None and (refused := first_refusal(settings.agents, self.home)):
            raise RunLoopError(refused)  # before a run row or worktree exists (T84)
        with self._mutex:
            self._check_free(project)
            lock = take_run_lock(workspace, project)
            try:
                with user_errors():
                    ticket = self._pick(project, ticket_id)
                    if ticket is None:
                        listing = list_tickets(project, projects_dir=self.projects_dir)
                        idle = explain_idle(listing.tickets)
                        reason = idle.message if idle is not None else "no ticket is ready"
                        raise RunLoopError(f"nothing to run in '{project}': {reason}")
                    ensure_no_operation(settings.repo_path)
                    ensure_clean(settings.repo_path)
                    begin: Begin
                    if needs_authoring(settings, ticket):  # in the worker: it takes an agent
                        run = self._open(settings, run_log, ticket)
                        begin = partial(self._begin, settings, workspace, run_log, ticket, run)
                    else:
                        begin = self._begin(settings, workspace, run_log, ticket, None)
                        run = begin.run
            except BaseException:
                lock.release()
                raise
            for warning in settings.agents.shell_warnings():
                logger.warning(warning, extra={"project": project, "run_id": run.id})
            session = Session.for_run(settings, mode)
            active = Active(ticket.id, run.id, Flags(), lock=lock, session=session)
            self._active[project] = active
            self._spawn(active, begin, AttemptKind.INITIAL, mode == "all")
            return run

    def _get_active(self, project: str, run_id: int | None) -> Active:
        active = self._active.get(project)
        if active is None:
            raise RunLoopError(f"no active run in '{project}'")
        if run_id is not None and run_id != active.run_id:
            raise NotFoundError(f"run {run_id} is not the active run in '{project}'")
        return active

    def pause(self, project: str, run_id: int | None = None) -> Run:
        """Stop after the current step; the ticket stays running, the run ``paused``."""
        _, _, run_log = self._project(project)
        with self._mutex:
            active = self._get_active(project, run_id)
            if active.thread is None:
                raise RunLoopError(f"run {active.run_id} in '{project}' is already paused")
            active.flags.pause.set()
            return run_log.get_run(active.run_id)

    def cancel(self, project: str, run_id: int | None = None) -> Run:
        """Stop the agent, remove the worktree and its branch, ticket back to ``ready``."""
        settings, _, run_log = self._project(project)
        with self._mutex:
            active = self._get_active(project, run_id)
            if active.thread is not None:
                active.flags.cancel.set()  # the worker stops the agent and cleans up
                return run_log.get_run(active.run_id)
            # Paused: no worker, so clean up here.
            self.timer.cancel(project)
            del self._active[project]
            with user_errors():
                self._manager(settings).teardown(active.ticket_id)
                run = run_log.set_run_status(
                    active.run_id, RunStatus.CANCELLED, "cancelled by the user"
                )
                self._ticket_status(project, active.ticket_id, "ready")
            record_phase(run_log, run.id, "cancelled", f"{active.ticket_id} · cancelled")
            return run

    def _resumable(self, project: str, run_log: RunLog) -> Run | None:
        """The newest paused or interrupted run whose ticket is still running."""
        seen: set[str] = set()
        for run in run_log.list_runs(limit=200):
            if run.kind is not RunKind.TICKET or run.ticket_id in seen:
                continue
            seen.add(run.ticket_id)
            if run.status not in (RunStatus.PAUSED, RunStatus.INTERRUPTED):
                continue
            ticket = load_ticket(project, run.ticket_id, projects_dir=self.projects_dir)
            if ticket.meta.status == "running":
                return run
        return None

    def resume(self, project: str, run_id: int | None = None) -> Run:
        """Continue a paused run, or one a stopped daemon interrupted, in its worktree,
        with a new attempt of the kind that was cut off."""
        settings, workspace, run_log = self._project(project)
        with self._mutex:
            active = self._active.get(project)
            if active is not None and active.thread is not None:
                self._check_free(project)
            with user_errors():
                found = (
                    run_log.get_run(active.run_id)
                    if active is not None
                    else self._resumable(project, run_log)
                )
            if found is None:
                raise RunLoopError(f"nothing to resume in '{project}'")
            if run_id is not None and run_id != found.id:
                raise NotFoundError(f"run {run_id} is not the run to resume in '{project}'")
            return self._continue(settings, workspace, run_log, found, None)

    def _continue(
        self,
        settings: Project,
        workspace: Path,
        run_log: RunLog,
        found: Run,
        integrator: Integrator | None,
        kind: AttemptKind | None = None,
    ) -> Run:
        """Pick ``found`` up again in its kept worktree, from where its attempts left off
        (or with a ``kind`` attempt)."""
        project = settings.name
        with self._mutex:
            lock = take_run_lock(workspace, project)
            try:
                with user_errors():
                    ticket = load_ticket(project, found.ticket_id, projects_dir=self.projects_dir)
                    manager = self._manager(settings)
                    worktree = manager.resume(ticket.id)
                    if found.status in (RunStatus.INTERRUPTED, RunStatus.BLOCKED):
                        run = run_log.reopen_run(found.id)
                    else:
                        run = run_log.set_run_status(found.id, RunStatus.RUNNING)
                    if found.status in (RunStatus.AWAITING_APPROVAL, RunStatus.BLOCKED):
                        self._ticket_status(project, ticket.id, "running")
                    if worktree is None:
                        reason = (
                            f"the worktree of {ticket.id} is gone; "
                            f"discard it with `spool run discard {ticket.id}`"
                        )
                        self._active.pop(project, None)
                        run_log.set_run_status(found.id, RunStatus.BLOCKED, reason)
                        self._ticket_status(project, ticket.id, "blocked")
                        raise RunLoopError(reason)
                    ctx = self._context(
                        settings, workspace, run_log, ticket, run, manager, worktree, integrator
                    )
            except BaseException:
                lock.release()
                raise
            self.timer.cancel(project)
            session = Session.load(settings, run_log, found)  # stored, so a restart keeps it
            active = Active(ticket.id, found.id, Flags(), lock=lock, session=session)
            self._active[project] = active
            ctx.phase("resumed", f"{ticket.id} · resumed (run {found.id})")
            kind = kind or resume_kind(run_log, found.id)
            self._spawn(active, ctx, kind, session is not None)  # an unattended run all goes on
            return ctx.run

    def approve(self, project: str, ticket_id: str) -> Run:
        """Integrate a ticket waiting in ``awaiting_approval`` (``approval.approve``)."""
        return approval.approve(self, project, ticket_id)

    def reject(self, project: str, ticket_id: str, note: str) -> Run:
        """A ``pr_changes`` attempt with ``note`` for a waiting ticket (``approval.reject``)."""
        return approval.reject(self, project, ticket_id, note)

    def unblock(self, project: str, ticket_id: str, note: str, reset_retries: bool = True) -> Run:
        """A ``pr_changes`` attempt with ``note`` for a blocked ticket (``approval.unblock``)."""
        return approval.unblock(self, project, ticket_id, note, reset_retries)

    def discard(self, project: str, ticket_id: str) -> None:
        """Remove the worktree of an interrupted or blocked ticket (``approval.discard``)."""
        approval.discard(self, project, ticket_id)

    def current(self, project: str) -> Current:
        _, _, run_log = self._project(project)
        with self._mutex:
            active = self._active.get(project)
            working = active is not None and active.thread is not None
            run_id = active.run_id if active is not None else None
        return details.current(run_log, project, active is not None, working, run_id)

    def wait(self, project: str, timeout: float | None = None) -> None:
        """Wait for the project's worker thread to finish (tests, shutdown)."""
        with self._mutex:
            active = self._active.get(project)
            thread = active.thread if active is not None else None
        if thread is not None:
            thread.join(timeout)

    def close(self) -> None:
        """Daemon shutdown: stop the timer and the agents; runs are left for recovery."""
        self.timer.close()
        with self._mutex:
            threads = []
            for active in self._active.values():
                if active.thread is not None:
                    active.flags.stop.set()
                    active.flags.cancel.set()
                    threads.append(active.thread)
        for thread in threads:
            thread.join(SHUTDOWN_WAIT_S)

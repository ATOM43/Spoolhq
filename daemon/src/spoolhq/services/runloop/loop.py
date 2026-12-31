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

from spoolhq.services.gates import run_gates
from spoolhq.services.git import GitError, Worktree, WorktreeManager, ensure_clean
from spoolhq.services.git import ensure_no_operation_in_progress as ensure_no_operation
from spoolhq.services.projects import (
    NO_TEST_COMMAND,
    Project,
    load_project,
    run_data_dir,
    settings_to_run,
)
from spoolhq.services.runloop import (
    approval,
    delivered,
    details,
    inputs,
    kept,
    queue,
    restore,
    roles,
    sandbox,
)
from spoolhq.services.runloop.acceptance import needs_authoring, prepare_cases
from spoolhq.services.runloop.delivery import Delivery
from spoolhq.services.runloop.integrator import Integrator
from spoolhq.services.runloop.lock import active_message, refuse_deleted, take_run_lock
from spoolhq.services.runloop.model import (
    Active,
    Agents,
    Current,
    Flags,
    GatesFn,
    Mode,
    NotFoundError,
    RunActiveError,
    RunContext,
    RunLoopError,
    WorktreeGoneError,
    record_phase,
    record_step,
    user_errors,
)
from spoolhq.services.runloop.outage import OutageError
from spoolhq.services.runloop.resolver import as_judged, resume_kind
from spoolhq.services.runloop.resume import ResumeTimer
from spoolhq.services.runloop.unattended import RESUMABLE, Session
from spoolhq.services.runloop.worker import Begin, work
from spoolhq.services.runs import (
    AttemptKind,
    KeptWork,
    Run,
    RunLog,
    RunRegistry,
    RunStatus,
    utc_now,
)
from spoolhq.services.scheduler import (
    explain_idle,
    next_ready,
    ticket_files_lock,
)
from spoolhq.services.tickets import Ticket, TicketListing, list_tickets, load_ticket

logger = logging.getLogger(__name__)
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
        self.timer = ResumeTimer(clock, partial(roles.auto_resume, self), poll_s=poll_s)

    # --- helpers ----------------------------------------------------------------------

    def _project(self, project: str, *, to_run: bool = False) -> tuple[Project, Path, RunLog]:
        """``to_run``: for starting something, so NotConfirmedError when nothing may run."""
        workspace = run_data_dir(project, self.projects_dir) if project else Path()
        if not project or not workspace.is_dir():
            raise NotFoundError(f"no project '{project}'")
        with user_errors():
            load = settings_to_run if to_run else load_project
            settings = load(project, projects_dir=self.projects_dir)
        return settings, workspace, self._registry.open(workspace).run_log

    def _manager(self, settings: Project) -> WorktreeManager:
        return WorktreeManager(
            settings.repo_path, settings.name, settings.default_branch, self.worktrees_dir
        )

    def _ticket_status(self, project: str, ticket_id: str, status: str) -> None:
        delivered.set_status(project, ticket_id, status, projects_dir=self.projects_dir)

    def active(self, project: str) -> bool:
        """Whether ``project`` has a running or paused run here."""
        with self._mutex:
            return project in self._active

    def _check_free(self, project: str) -> None:
        refuse_deleted(self._registry, project, self.projects_dir)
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
            ticket=as_judged(ticket, settings, settings.repo_path, run_log, run.id),
            run=run,
            run_log=run_log,
            worktrees=manager,
            worktree=worktree,
            agents=self.agents or Agents.for_project(settings.agents),
            integrator=integrator or self.integrator,
            gates=self.gates,
            sandbox=sandbox.gate_sandbox(settings, self.home),
            flags=Flags(),
            clock=self.clock,
        )

    def _listing(self, project: str) -> TicketListing:
        """Every ticket, read under the lock, so never a plan that is half written."""
        with ticket_files_lock(run_data_dir(project, self.projects_dir)):
            return list_tickets(project, projects_dir=self.projects_dir)

    def _pick(self, project: str, ticket_id: str | None) -> Ticket | None:
        listing = self._listing(project)
        if ticket_id is None:
            return next_ready(listing.tickets)
        ticket = next((t for t in listing.tickets if t.id == ticket_id), None)
        if ticket is None:
            raise NotFoundError(f"ticket {ticket_id} not found in '{project}'")
        if ticket.meta.status != "ready":
            raise RunLoopError(f"{ticket_id} is {ticket.meta.status}, not ready")
        return ticket

    def _open(self, settings: Project, run_log: RunLog, ticket: Ticket, mode: Mode) -> Run:
        """Ticket → running and a new run row."""
        self._ticket_status(settings.name, ticket.id, "running")
        run = run_log.start_run(ticket.id)
        text = f"{ticket.id} · {ticket.meta.title} · run {run.id}"
        record_phase(run_log, run.id, "picked", text, mode=mode)
        return run

    def _begin(
        self,
        settings: Project,
        workspace: Path,
        run_log: RunLog,
        ticket: Ticket,
        run: Run | None,
        mode: Mode,
    ) -> RunContext:
        """A new run row (unless ``run``), the ticket's acceptance cases on main, then its
        worktree."""
        project, tid = settings.name, ticket.id
        run = run or self._open(settings, run_log, ticket, mode)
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
        if worktree.plan_stays:
            why = "the repository uses sparse checkout itself, so .spoolhq/ stays in the worktree"
            ctx.phase("worktree", f"{tid} · worktree · {why}")
        record_step(run_log, run.id, "worktree", "passed")
        return ctx

    def _spawn(self, active: Active, ctx: Begin, kind: AttemptKind | None) -> None:
        """``ctx`` may still have to be made, in the worker: a ticket that is written its
        acceptance cases first, which takes an agent."""
        project = ctx.project.name if isinstance(ctx, RunContext) else ctx.args[0].name
        active.thread = threading.Thread(
            target=work,
            args=(self, active, project, ctx, kind),
            name=f"spoolhq-run-{project}",
            daemon=True,
        )
        active.thread.start()

    def _release(self, project: str, active: Active, *, keep: bool) -> None:
        with self._mutex:
            if active.lock is not None:
                active.lock.release()
                active.lock = None
            active.thread = None
            if not keep and self._active.get(project) is active:
                restore.take_next(self, project)

    # --- requests ---------------------------------------------------------------------

    def start(
        self,
        project: str,
        mode: Mode = "next",
        ticket_id: str | None = None,
        *,
        enqueue: Callable[[], None] | None = None,
    ) -> Run:
        """Start a run of ``ticket_id`` or the next ready ticket (``all``: then the next…).
        ``all`` and ``queue`` take the tickets that wait to be unblocked first; ``enqueue``
        adds some, once nothing else can refuse the start."""
        mode = "ticket" if ticket_id is not None else mode
        settings, _, _ = self._project(project)
        behind = delivered.before_start(settings)  # waits for the network: not under the lock
        # As the repository has it now.
        settings, workspace, run_log = self._project(project, to_run=True)
        if settings.commands.test is None:
            raise RunLoopError(NO_TEST_COMMAND)
        roles.check(self, settings)  # before a run row or worktree exists
        with self._mutex:
            if ticket_id is not None:
                restore.refuse_waiting(self, project, run_log, ticket_id)
            self._check_free(project)
            lock = take_run_lock(workspace, project)
            try:
                with user_errors():
                    if enqueue is not None:
                        ensure_no_operation(settings.repo_path)
                        ensure_clean(settings.repo_path)
                        enqueue()
                    if mode in ("all", "queue"):
                        ticket = queue.next_ticket(self, project, run_log, mode)
                    else:
                        ticket = self._pick(project, ticket_id)
                    if ticket is None:
                        idle = explain_idle(self._listing(project).tickets)
                        reason = idle.message if idle is not None else "no ticket is ready"
                        raise RunLoopError(f"nothing to run in '{project}': {reason}")
                    ensure_no_operation(settings.repo_path)
                    ensure_clean(settings.repo_path)
                    ticket = inputs.first_to_start(self, settings, run_log, ticket, mode, behind)
                    begin: Begin
                    where, kind = (settings, workspace, run_log), AttemptKind.INITIAL
                    if ticket.meta.status == "blocked":  # from the queue
                        run, begin, kind = queue.take(self, *where, ticket.id, mode, behind)
                    elif needs_authoring(settings, workspace, ticket):  # an agent: in the worker
                        run = self._open(settings, run_log, ticket, mode)
                        begin = partial(self._begin, *where, ticket, run, mode)
                    else:
                        begin = self._begin(*where, ticket, None, mode)
                        run = begin.run
            except BaseException:
                lock.release()
                raise
            for warning in settings.agents.shell_warnings():
                logger.warning(warning, extra={"project": project, "run_id": run.id})
            session = Session.for_run(settings, mode)
            active = Active(ticket.id, run.id, Flags(), lock=lock, session=session, mode=mode)
            self._active[project] = active
            self._spawn(active, begin, kind)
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
            # Paused: no worker, so clean up here. If that fails, the run stays paused.
            try:
                with user_errors():
                    manager, tid = self._manager(settings), active.ticket_id
                    kept.keep(run_log, manager, tid, active.run_id, "cancelled")
                    manager.teardown(tid)
                    run = run_log.set_run_status(
                        active.run_id, RunStatus.CANCELLED, "cancelled by the user"
                    )
                    self._ticket_status(project, active.ticket_id, "ready")
            finally:
                restore.take_next(self, project)
            record_phase(run_log, run.id, "cancelled", f"{active.ticket_id} · cancelled")
            return run

    def resume(self, project: str, run_id: int | None = None) -> Run:
        """Continue a paused run, or one a stopped daemon interrupted (``restore.to_resume``
        says which), in its worktree, with a new attempt of the kind that was cut off."""
        settings, workspace, run_log = self._project(project, to_run=True)
        roles.check(self, settings)
        try:
            behind = restore.catch_up(self, settings, run_id)
        except OutageError as exc:
            return restore.pause_again(self, project, run_id, exc)
        with self._mutex:
            active = self._active.get(project)
            if active is not None and active.thread is not None:
                self._check_free(project)
            found = restore.to_resume(self, project, run_log, run_id)
            if found.status is RunStatus.PAUSED:
                with user_errors():
                    fresh = inputs.never_started(self, settings, run_log, found)
                if fresh:  # it waited for a confirmation or the network (``pause_before``)
                    return inputs.resume(self, settings, workspace, run_log, found, behind)
            return self._continue(settings, workspace, run_log, found, None)

    def _reopen(
        self,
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
                run_log.set_run_status(found.id, RunStatus.BLOCKED, reason)
                self._ticket_status(project, ticket.id, "blocked")
                raise WorktreeGoneError(reason)
            return self._context(
                settings, workspace, run_log, ticket, run, manager, worktree, integrator
            )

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
            refuse_deleted(self._registry, project, self.projects_dir)
            lock = take_run_lock(workspace, project)
            try:
                ctx = self._reopen(settings, workspace, run_log, found, integrator)
            except BaseException as exc:
                if isinstance(exc, WorktreeGoneError):
                    restore.take_next(self, project)
                lock.release()
                raise
            ticket = ctx.ticket
            self.timer.cancel(project)
            session = Session.load(settings, run_log, found)  # stored, so a restart keeps it
            # A run that was cut off goes on as what it was (``run all`` with the next ticket).
            cut_off = found.status in RESUMABLE
            mode = (queue.stored_mode(run_log, found) if cut_off else None) or "ticket"
            active = Active(ticket.id, found.id, Flags(), lock=lock, session=session, mode=mode)
            self._active[project] = active
            text = f"{ticket.id} · resumed (run {found.id})"
            record_phase(run_log, found.id, "resumed", text, mode=mode)
            self._spawn(active, ctx, kind or resume_kind(run_log, found.id))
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

    def kept(self, project: str) -> list[KeptWork]:
        """The finished attempts of cancelled and discarded tickets that are still there."""
        settings, _, run_log = self._project(project)
        with user_errors():
            return kept.kept_work(run_log, settings.repo_path)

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
        """Daemon shutdown: stop the timer and the agents; working runs are left for
        recovery, and paused ones stay paused (``restore.restore_paused``)."""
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

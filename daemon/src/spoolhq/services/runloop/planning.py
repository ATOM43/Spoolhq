"""Plan generation on the daemon: ``generate_plan`` in a worker thread, recorded in the
run log as a run of kind ``plan`` with one attempt and its usage. The design run that
writes the UI spec (``ui_spec.ensure_ui_spec``) comes first, in the same attempt, and in a
project without commands the choice of its template (``stack.ensure_stack``) before that.

The checks that need no agent (the project, ``CONTEXT.md``, valid ticket files) run before
the run starts, so the caller gets those errors at once; one plan per project runs at a time.

Approving a plan starts a second background ``plan`` run that writes the approved
tickets' acceptance cases (``acceptance.author_plan``); approval itself returns at once.

A ticket run may go on beside it: ``planner.write_plan`` writes under the ticket lock.
"""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from spoolhq.services.agents import AgentRunner
from spoolhq.services.endpoints.resolve import role_problem
from spoolhq.services.planner import (
    PlanInvalid,
    PlannerError,
    PlanOverview,
    PlanResult,
    UiSpecResult,
    UiSpecView,
    approve_plan,
    design_policy,
    generate_plan,
    load_existing,
    plan_overview,
    read_spec,
    read_ui_spec,
)
from spoolhq.services.projects import (
    NotConfirmed,
    Project,
    check_plannable,
    load_project,
    run_data_dir,
    settings_to_run,
)
from spoolhq.services.runloop.acceptance import author_plan, cases_to_write
from spoolhq.services.runloop.lock import refuse_deleted
from spoolhq.services.runloop.model import (
    NotFoundError,
    RunActiveError,
    RunLoopError,
    record_phase,
    record_step,
    user_errors,
)
from spoolhq.services.runloop.prompting import folder_code_map, plan_notes
from spoolhq.services.runloop.transcript import Recorder
from spoolhq.services.runloop.ui_spec import UiSpecStep, ensure_ui_spec
from spoolhq.services.runs import (
    Attempt,
    AttemptKind,
    AttemptStatus,
    Run,
    RunLog,
    RunRegistry,
    RunStatus,
    append_transcript,
    latest_plan_run,
)
from spoolhq.services.stack import (
    PlannedStack,
    StackError,
    StackResult,
    check_choosable,
    ensure_stack,
)
from spoolhq.services.tickets import Ticket

logger = logging.getLogger(__name__)

SHUTDOWN_WAIT_S = 20.0
PLANNING = "Planning is running. Wait until it has finished, or cancel it"


@dataclass
class _Job:
    run_id: int
    thread: threading.Thread
    cancel: threading.Event


@dataclass(frozen=True)
class PlanRun:
    """A run that drafts the plan, and its one attempt's number (None before it starts)."""

    run: Run
    attempt: int | None


class _Steps:
    """A plan run's ``step`` events: at most one step runs, and ``end`` ends it."""

    def __init__(self, run_log: RunLog, attempt: Attempt) -> None:
        self._log, self._attempt = run_log, attempt
        self._name: str | None = None
        self._tries = 1

    def _record(self, state: str, reused: str | None = None) -> None:
        assert self._name is not None  # noqa: S101 - a programming error
        extra = {"attempt": self._tries, **({"reused": reused} if reused else {})}
        record_step(self._log, self._attempt.run_id, self._name, state, self._attempt, extra)

    def start(self, name: str, *, running: bool = True) -> None:
        """``running`` false is for a step that is about to be skipped."""
        self._name, self._tries = name, 1
        if running:
            self._record("running")

    def retry(self) -> None:
        """The step's agent is asked again after an invalid answer."""
        self._tries += 1
        self._record("running")

    def end(self, state: str, reused: str | None = None) -> None:
        if self._name is not None:
            self._record(state, reused)
            self._name = None


class PlanJobs:
    """Starts plan generation for the daemon's projects and approves plans."""

    def __init__(
        self,
        registry: RunRegistry,
        *,
        projects_dir: Path,
        home: Path,
        runner: AgentRunner | None = None,
    ) -> None:
        """Without ``runner``, each project's ``agents.planner`` backend is used."""
        self._registry = registry
        self.projects_dir = projects_dir
        self.home = home
        self.runner = runner
        self._mutex = threading.Lock()
        self._jobs: dict[str, _Job] = {}
        self._cases: dict[str, list[_Job]] = {}
        self._closing = False

    def _workspace(self, project: str) -> Path:
        workspace = run_data_dir(project, self.projects_dir) if project else Path()
        if not project or not workspace.is_dir():
            raise NotFoundError(f"no project '{project}'")
        return workspace

    def start(self, project: str, template_description: str | None = None) -> Run:
        """Start generating ``project``'s plan; returns the ``plan`` run (``running``)."""
        workspace = self._workspace(project)
        with user_errors():
            settings = settings_to_run(project, projects_dir=self.projects_dir)
            check_plannable(project, projects_dir=self.projects_dir)
            if settings.commands.test is None:
                check_choosable(settings, projects_dir=self.projects_dir)
        if self.runner is None and (problem := role_problem(settings.agents, "planner", self.home)):
            raise RunLoopError(problem)
        runner = self.runner or settings.agents.runner_for("planner")
        try:
            read_spec(workspace)
            load_existing(project, projects_dir=self.projects_dir)
            if settings.context.ui_spec:
                design_policy(settings, self.home)
        except PlannerError as exc:
            raise RunLoopError(str(exc)) from exc
        with self._mutex:
            refuse_deleted(self._registry, project, self.projects_dir)
            job = self._jobs.get(project)
            if job is not None and job.thread.is_alive():
                raise RunActiveError(
                    f"a plan is already being generated for '{project}' (run {job.run_id})"
                )
            run_log = self._registry.open(workspace).run_log
            run = run_log.start_plan_run(planner=True)
            attempt = run_log.start_attempt(run.id, AttemptKind.PLAN, backend=runner.name)
            cancel = threading.Event()
            thread = threading.Thread(
                target=self._work,
                args=(project, settings, runner, run_log, attempt, template_description, cancel),
                name=f"plan-{project}",
                daemon=True,
            )
            self._jobs[project] = _Job(run.id, thread, cancel)
            thread.start()
        return run

    def _work(
        self,
        project: str,
        settings: Project,
        runner: AgentRunner,
        run_log: RunLog,
        attempt: Attempt,
        template_description: str | None,
        cancel: threading.Event,
    ) -> None:
        result: PlanResult | None = None
        step = UiSpecStep()
        steps, recorder = _Steps(run_log, attempt), Recorder(run_log, attempt)

        def report(line: str) -> None:
            record_phase(run_log, attempt.run_id, "ui_spec", line, attempt)

        def on_raw(message: dict[str, Any]) -> None:
            append_transcript(attempt, message)

        error: str | None = None
        stack: PlannedStack | None = None
        code_map: str | None = None
        try:
            if settings.commands.test is None:
                steps.start("stack")
                chosen = ensure_stack(
                    settings,
                    runner,
                    projects_dir=self.projects_dir,
                    home=self.home,
                    cancel=cancel,
                    on_raw=on_raw,
                    on_event=recorder,
                    on_retry=steps.retry,
                )
                if chosen.run is not None:
                    self._add_usage(run_log, attempt, chosen.run)
                stack, error = chosen.stack, chosen.error
                if stack is not None:
                    line = f"stack: {stack.choice.template or 'new stack'}: {stack.choice.reason}"
                    record_phase(run_log, attempt.run_id, "stack", line, attempt)
                    steps.end("skipped" if chosen.reused else "passed", chosen.reused)
            if error is None:
                steps.start("code_map")
                data, notes = run_data_dir(project, self.projects_dir), plan_notes(run_log, attempt)
                code_map = folder_code_map(settings, data, self.home, say=notes, cancel=cancel)
                steps.end("passed" if code_map else "skipped")
            if error is None and not cancel.is_set():
                steps.start("ui_spec", running=settings.context.ui_spec)
                step = ensure_ui_spec(
                    settings,
                    runner,
                    projects_dir=self.projects_dir,
                    home=self.home,
                    template_description=template_description,
                    on_raw=on_raw,
                    on_event=recorder,
                    on_retry=steps.retry,
                    cancel=cancel,
                    code_map=code_map,
                    report=report,
                    stack=stack,
                )
                if step.run is not None:
                    self._add_usage(run_log, attempt, step.run)
                for note in step.notes:
                    report(note)
                error = step.error
                if error is None:
                    skipped = step.reused or not settings.context.ui_spec
                    steps.end("skipped" if skipped else "passed", step.reused)
            if error is None and not cancel.is_set():
                steps.start("plan")
                result = generate_plan(
                    project,
                    runner,
                    projects_dir=self.projects_dir,
                    home=self.home,
                    template_description=template_description,
                    on_raw=on_raw,
                    on_event=recorder,
                    on_retry=steps.retry,
                    cancel=cancel,
                    code_map=code_map,
                    ui_spec=step.text,
                    stack=stack,
                )
                for line in (*result.fixed, *result.renumbered):
                    record_phase(run_log, attempt.run_id, "plan", line, attempt)
                error = result.error
                if error is None:
                    steps.end("passed")
        except Exception as exc:
            logger.exception("plan generation failed", extra={"project": project})
            error = (
                str(exc) if isinstance(exc, PlannerError | StackError) else f"internal error: {exc}"
            )
        try:
            written = result is not None and result.error is None
            cancelled = cancel.is_set() and not written
            steps.end("skipped" if cancelled else "failed")  # only a step that still runs
            self._record(run_log, attempt, result, error, step, cancelled)
        except Exception:
            logger.exception("cannot record the plan run", extra={"project": project})

    @staticmethod
    def _add_usage(
        run_log: RunLog, attempt: Attempt, used: PlanResult | UiSpecResult | StackResult
    ) -> None:
        run_log.record_usage(
            attempt.id,
            used.input_tokens,
            used.output_tokens,
            used.cost_micro_usd,
            used.cache_read_tokens,
        )

    def _record(
        self,
        run_log: RunLog,
        attempt: Attempt,
        result: PlanResult | None,
        error: str | None,
        step: UiSpecStep,
        cancelled: bool,
    ) -> None:
        if result is not None:
            self._add_usage(run_log, attempt, result)
        cancelled = cancelled or step.cancelled
        reason: str | None
        if error is None and result is not None:
            reason = f"{len(result.written)} draft tickets written"
            if result.rejected:
                reason += f"; {len(result.rejected)} items to fix before approval"
            if step.summary:
                reason += f"; {step.summary}"
            statuses = (AttemptStatus.APPROVED, RunStatus.DONE)
        elif cancelled:
            reason = "cancelled: SpoolHQ stopped" if self._closing else "cancelled by the user"
            statuses = (AttemptStatus.CANCELLED, RunStatus.CANCELLED)
        else:
            reason, statuses = error, (AttemptStatus.ERROR, RunStatus.BLOCKED)
        run_log.finish_attempt(attempt.id, statuses[0])
        run_log.set_run_status(attempt.run_id, statuses[1], reason)

    def approve(self, project: str) -> tuple[str, ...]:
        """Move every draft of ``project`` to ``ready``; PlanInvalid lists the plan's
        problems, RunLoopError any other refusal."""
        workspace = self._workspace(project)
        try:
            approved = approve_plan(project, projects_dir=self.projects_dir)
        except PlanInvalid:
            raise
        except PlannerError as exc:
            raise RunLoopError(str(exc)) from exc
        try:
            self._start_cases(project, workspace, approved)
        except Exception:  # the plan is approved; each ticket writes its cases when it runs
            logger.exception("cannot start writing acceptance cases", extra={"project": project})
        return approved

    def _start_cases(self, project: str, workspace: Path, approved: tuple[str, ...]) -> None:
        tickets = cases_to_write(project, approved, projects_dir=self.projects_dir)
        if not tickets:
            return
        try:
            settings = settings_to_run(project, projects_dir=self.projects_dir)
        except NotConfirmed:
            return  # each ticket writes its cases when it runs
        runner = self.runner or settings.agents.runner_for("planner")
        with self._mutex:
            refuse_deleted(self._registry, project, self.projects_dir)
            run_log = self._registry.open(workspace).run_log
            run = run_log.start_plan_run()
            attempt = run_log.start_attempt(run.id, AttemptKind.PLAN, backend=runner.name)
            cancel = threading.Event()
            thread = threading.Thread(
                target=self._cases_work,
                args=(settings, workspace, tickets, runner, run_log, attempt, cancel),
                name=f"plan-cases-{project}",
                daemon=True,
            )
            jobs = [job for job in self._cases.get(project, []) if job.thread.is_alive()]
            self._cases[project] = [*jobs, _Job(run.id, thread, cancel)]
            thread.start()

    def _cases_work(
        self,
        settings: Project,
        workspace: Path,
        tickets: list[Ticket],
        runner: AgentRunner,
        run_log: RunLog,
        attempt: Attempt,
        cancel: threading.Event,
    ) -> None:
        def report(line: str) -> None:
            record_phase(run_log, attempt.run_id, "acceptance", line)

        try:
            done = author_plan(
                settings, workspace, tickets, runner, self.home, cancel=cancel, report=report
            )
            run_log.record_usage(
                attempt.id, done.input_tokens, done.output_tokens, done.cost_micro_usd
            )
            reason = done.summary(len(tickets))
            ok = not done.failed and not cancel.is_set()
        except Exception as exc:
            logger.exception("writing acceptance cases failed", extra={"project": settings.name})
            reason, ok = f"internal error: {exc}", False
        statuses = (
            (AttemptStatus.APPROVED, RunStatus.DONE)
            if ok
            else (AttemptStatus.ERROR, RunStatus.BLOCKED)
        )
        try:
            run_log.finish_attempt(attempt.id, statuses[0])
            run_log.set_run_status(attempt.run_id, statuses[1], reason)
        except Exception:
            logger.exception("cannot record the acceptance run", extra={"project": settings.name})

    def cancel(self, project: str) -> Run:
        """Ask ``project``'s planner to stop, and return its run. Its thread ends the run as
        ``cancelled`` and changes no ticket. Never touches a ticket run or the run that
        writes acceptance cases; RunLoopError when no plan is being generated."""
        workspace = self._workspace(project)
        with self._mutex:
            job = self._jobs.get(project)
            if job is None or not job.thread.is_alive():
                raise RunLoopError(f"no plan is being generated for '{project}'")
            job.cancel.set()
        return self._registry.open(workspace).run_log.get_run(job.run_id)

    def latest(self, project: str) -> PlanRun | None:
        """The project's newest plan run, whatever else runs."""
        run_log = self._registry.open(self._workspace(project)).run_log
        run = latest_plan_run(run_log)
        if run is None:
            return None
        attempts = run_log.list_attempts(run.id)
        return PlanRun(run, attempts[-1].number if attempts else None)

    def ui_spec(self, project: str) -> UiSpecView:
        """The project's UI spec as it is now; NotFoundError without one."""
        workspace = self._workspace(project)
        with user_errors():
            settings = load_project(project, projects_dir=self.projects_dir)
        if not settings.context.ui_spec:
            raise NotFoundError(f"the UI spec is turned off for '{project}'")
        try:
            view = read_ui_spec(settings, workspace)
        except PlannerError as exc:
            raise RunLoopError(str(exc)) from exc
        if view is None:
            raise NotFoundError(f"'{project}' has no UI spec yet")
        return view

    def planning(self, project: str) -> bool:
        """Whether ``project``'s planner runs here now."""
        with self._mutex:
            job = self._jobs.get(project)
            return job is not None and job.thread.is_alive()

    @contextmanager
    def not_planning(self, project: str) -> Iterator[None]:
        """No planner starts meanwhile; RunLoopError when one runs already."""
        with self._mutex:
            job = self._jobs.get(project)
            if job is not None and job.thread.is_alive():
                raise RunLoopError(PLANNING)
            yield

    def writing_cases(self, project: str) -> bool:
        """Whether an approved plan's acceptance cases are being written here now."""
        with self._mutex:
            return any(job.thread.is_alive() for job in self._cases.get(project, []))

    def overview(self, project: str) -> PlanOverview:
        """The project's plan, ``planning`` while its planner runs here."""
        self._workspace(project)
        planning = self.planning(project)
        return plan_overview(project, projects_dir=self.projects_dir, planning=planning)

    def wait(self, project: str, timeout: float | None = None) -> None:
        """Wait for the project's plan thread to finish (tests, shutdown)."""
        with self._mutex:
            jobs = [self._jobs[project]] if project in self._jobs else []
            jobs += self._cases.get(project, [])
        for job in jobs:
            job.thread.join(timeout)

    def close(self) -> None:
        """Daemon shutdown: cancel the planners and wait for their threads."""
        self._closing = True
        with self._mutex:
            jobs = list(self._jobs.values())
            jobs += [job for listed in self._cases.values() for job in listed]
        for job in jobs:
            job.cancel.set()
        for job in jobs:
            job.thread.join(SHUTDOWN_WAIT_S)

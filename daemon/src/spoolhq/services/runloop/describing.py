"""Describing an existing project on the daemon (T141): ``describe_project`` in a worker
thread, one at a time for each project, recorded in the run log as a run of kind ``describe``
with its usage. The last job of a project stays in memory, so the app finds it again.

Only the end writes something: the draft of ``CONTEXT.md`` in the workspace, unless the user
wrote there meanwhile. A failed, cancelled or stopped job leaves the text as it was.
"""

import copy
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from spoolhq.services.agents import AgentRunner, Outcome
from spoolhq.services.codegraph import MAPPING
from spoolhq.services.git import GitError, run_git, status_entries
from spoolhq.services.planner import (
    BUILT,
    DescribeResult,
    Description,
    PlannerError,
    describe_project,
    description_text,
)
from spoolhq.services.projects import (
    Drafted,
    Project,
    ProjectError,
    check_describable,
    keep_description,
    open_plan,
    run_data_dir,
    settings_to_run,
    text_now,
)
from spoolhq.services.runloop.drafting import DraftJobs, planner_runner
from spoolhq.services.runloop.lock import refuse_deleted
from spoolhq.services.runloop.loop import RunLoop
from spoolhq.services.runloop.model import (
    NotFoundError,
    RunActiveError,
    record_phase,
    record_step,
    user_errors,
)
from spoolhq.services.runloop.plan_record import not_recorded, started
from spoolhq.services.runloop.planning import PlanJobs
from spoolhq.services.runloop.prompting import folder_code_map, plan_notes
from spoolhq.services.runs import (
    Attempt,
    AttemptKind,
    AttemptStatus,
    RunKind,
    RunLog,
    RunRegistry,
    RunStatus,
    append_transcript,
)

logger = logging.getLogger(__name__)

CANCEL_WAIT_S = 15.0
SHUTDOWN_WAIT_S = 20.0
Step = Literal["graphify", "code_map", "read"]
MAP_STEPS: tuple[Step, ...] = ("graphify", "code_map")
DIRTY = "The repository has uncommitted changes, which may be in the text"
KEPT = "You changed CONTEXT.md meanwhile, so your text stays and the draft is dropped"


@dataclass
class DescribeJob:
    project: str
    run_id: int
    started_at: str
    step: Step
    state: Literal["running", "succeeded", "failed", "cancelled"] = "running"
    error: str | None = None
    kept: bool = False
    """The user wrote something meanwhile, so nothing was written."""
    notes: list[str] = field(default_factory=list)
    """What the user should know about the draft, like a map that couldn't be made."""
    skipped: list[Step] = field(default_factory=list)
    """The steps without a result: there is no code map."""


@dataclass(frozen=True)
class _Work:
    job: DescribeJob
    settings: Project
    runner: AgentRunner
    run_log: RunLog
    attempt: Attempt
    commit: str
    before: bytes
    """``CONTEXT.md`` when the job started."""
    cancel: threading.Event


class DescribeJobs:
    """Starts, reads and cancels the daemon's descriptions."""

    def __init__(
        self,
        registry: RunRegistry,
        *,
        projects_dir: Path,
        home: Path,
        loop: RunLoop,
        plans: PlanJobs,
        drafts: DraftJobs,
        runner: AgentRunner | None = None,
    ) -> None:
        """Without ``runner``, each project's ``agents.planner`` backend is used."""
        self._registry = registry
        self.projects_dir, self.home = projects_dir, home
        self._loop, self._plans, self._drafts, self.runner = loop, plans, drafts, runner
        self._lock = threading.Lock()
        self._jobs: dict[str, tuple[DescribeJob, threading.Event, threading.Thread]] = {}
        plans.others.append(lambda p: f"'{p}' is being described" if self.describing(p) else None)

    def start(self, project: str, *, replace: bool = False) -> DescribeJob:
        """Start describing ``project``; RunLoopError with the reason if it can't. ``replace``:
        a text that the user wrote or changed may go."""
        workspace = run_data_dir(project, self.projects_dir) if project else Path()
        if not project or not workspace.is_dir():
            raise NotFoundError(f"no project '{project}'")
        with user_errors():
            settings = settings_to_run(project, projects_dir=self.projects_dir)
            check_describable(settings, projects_dir=self.projects_dir, replace=replace)
            head = run_git(["rev-parse", "HEAD"], settings.repo_path).check().stdout.strip()
        runner = planner_runner(settings, self.runner, self.home, "describe the project")
        with self._loop._mutex:
            self._loop._check_free(project)
        if self._plans.planning(project):
            raise RunActiveError(f"a plan is being generated for '{project}'")
        if self._drafts.drafting(project):
            raise RunActiveError(f"tickets are being drafted for '{project}'")
        with self._lock:
            refuse_deleted(self._registry, project, self.projects_dir)
            if self._alive(project):
                raise RunActiveError(f"'{project}' is being described already")
            with user_errors():
                before = text_now(open_plan(project, projects_dir=self.projects_dir))
            run_log = self._registry.open(workspace).run_log
            run = run_log.start_plan_run(RunKind.DESCRIBE)
            with started(run_log, run.id):
                attempt = run_log.start_attempt(run.id, AttemptKind.DESCRIBE, backend=runner.name)
                job = DescribeJob(project, run.id, run.started_at, "graphify")
                if not settings.context.code_map_chars:
                    job.step, job.skipped = "read", list(MAP_STEPS)
                cancel = threading.Event()
                work = _Work(job, settings, runner, run_log, attempt, head, before, cancel)
                thread = threading.Thread(
                    target=self._work, args=(work,), name=f"describe-{project}", daemon=True
                )
                thread.start()
                self._jobs[project] = (job, cancel, thread)
                return copy.deepcopy(job)

    def _note(self, work: _Work, line: str) -> None:
        with self._lock:
            work.job.notes.append(line)
        record_phase(work.run_log, work.attempt.run_id, "describe", line, work.attempt)

    def _step(self, work: _Work, step: Step) -> None:
        """Go on to ``step``, and record how the one before it ended, for the run's replay."""
        job = work.job
        if step != job.step and job.step not in job.skipped:
            self._record_step(work, job.step, "passed")
        with self._lock:
            job.step = step
        self._record_step(work, step, "running")

    @staticmethod
    def _record_step(work: _Work, step: Step, state: str) -> None:
        record_step(work.run_log, work.attempt.run_id, step, state, work.attempt)

    def _map(self, work: _Work) -> str | None:
        """The code map; without one the agent reads on its own, and a note says why."""
        lines: list[str] = []
        record = plan_notes(work.run_log, work.attempt)

        def say(line: str) -> None:
            lines.append(line)
            if line == MAPPING:
                self._step(work, "code_map")
            record(line)

        workspace = run_data_dir(work.job.project, self.projects_dir)
        found = folder_code_map(work.settings, workspace, self.home, say=say, cancel=work.cancel)
        if found is None and lines and not work.cancel.is_set():
            with self._lock:
                work.job.notes.append(lines[-1])
                work.job.skipped = list(MAP_STEPS[MAP_STEPS.index(work.job.step) :])
            for step in work.job.skipped:
                self._record_step(work, step, "skipped")
        return found

    def _work(self, work: _Work) -> None:
        job = work.job
        result: DescribeResult | None = None
        error: str | None = None
        written = False

        def on_raw(message: dict[str, Any]) -> None:
            append_transcript(work.attempt, message)

        try:
            for step in job.skipped:
                self._record_step(work, step, "skipped")
            if not job.skipped:
                self._record_step(work, job.step, "running")
            if status_entries(work.settings.repo_path):
                self._note(work, DIRTY)
            code_map = self._map(work)
            if not work.cancel.is_set():
                self._step(work, "read")
                result = describe_project(
                    work.settings,
                    work.commit,
                    work.runner,
                    projects_dir=self.projects_dir,
                    home=self.home,
                    cancel=work.cancel,
                    on_raw=on_raw,
                    code_map=code_map,
                )
                error = result.error
                if result.description is not None and not work.cancel.is_set():
                    self._keep(work, result.description)
                    written = True  # a cancel comes too late now
        except Exception as exc:
            logger.exception("describing failed", extra={"project": job.project})
            known = isinstance(exc, PlannerError | ProjectError | GitError)
            error = str(exc) if known else f"internal error: {exc}"
        stopped = result is not None and result.outcome is Outcome.CANCELLED
        cancelled = not written and (stopped or work.cancel.is_set())
        try:
            if not cancelled:
                self._record_step(work, job.step, "failed" if error else "passed")
            self._record(work, result, cancelled, error)
        except Exception as exc:
            logger.exception("cannot record the description", extra={"project": job.project})
            not_recorded(work.run_log, job.run_id, exc)
        with self._lock:
            job.state = "cancelled" if cancelled else "failed" if error else "succeeded"
            job.error = None if cancelled else error

    def _keep(self, work: _Work, found: Description) -> None:
        commands = work.settings.commands.model_dump(exclude_none=True)
        written = description_text(work.job.project, found, commands)
        if written.left_out:
            built = written.left_out[0].name == BUILT
            features = len(written.left_out) - built
            left = [f'"{BUILT}"'] * built + [f"{features} features"] * (features > 0)
            self._note(work, f"The text is full. Left out: {' and '.join(left)}")
        drafted = Drafted(
            written.text, work.commit, found.unconfirmed, written.shortened, written.left_out
        )
        if not keep_description(
            work.job.project, drafted, work.before, projects_dir=self.projects_dir
        ):
            work.job.kept = True
            self._note(work, KEPT)

    @staticmethod
    def _record(
        work: _Work, result: DescribeResult | None, cancelled: bool, error: str | None
    ) -> None:
        run_log, attempt = work.run_log, work.attempt
        if result is not None:
            run_log.record_usage(
                attempt.id,
                result.input_tokens,
                result.output_tokens,
                result.cost_micro_usd,
                result.cache_read_tokens,
            )
        reason: str | None
        if cancelled:
            reason, statuses = "cancelled", (AttemptStatus.CANCELLED, RunStatus.CANCELLED)
        elif error is not None:
            reason, statuses = error, (AttemptStatus.ERROR, RunStatus.BLOCKED)
        else:
            count = len(result.description.features) if result and result.description else 0
            reason = (
                KEPT if work.job.kept else f"{count} feature{'' if count == 1 else 's'} described"
            )
            statuses = (AttemptStatus.APPROVED, RunStatus.DONE)
        run_log.finish_attempt(attempt.id, statuses[0])
        run_log.set_run_status(attempt.run_id, statuses[1], reason)

    def _alive(self, project: str) -> bool:
        found = self._jobs.get(project)
        return found is not None and found[0].state == "running"

    def describing(self, project: str) -> bool:
        """Whether ``project`` is being described now."""
        with self._lock:
            return self._alive(project)

    def latest(self, project: str) -> DescribeJob | None:
        """A copy of the project's last job since the daemon started, as it is now."""
        with self._lock:
            found = self._jobs.get(project)
            return copy.deepcopy(found[0]) if found else None

    def wait(self, project: str, timeout: float | None = None) -> DescribeJob:
        """The last job, once its thread ended or after ``timeout``; NotFoundError without one."""
        with self._lock:
            found = self._jobs.get(project)
        if found is None:
            raise NotFoundError(f"'{project}' was not described since SpoolHQ started")
        found[2].join(timeout)
        with self._lock:
            return copy.deepcopy(found[0])

    def cancel(self, project: str) -> DescribeJob:
        """Stop the job and wait (up to 15 s) for it to end; an ended one stays as it is."""
        with self._lock:
            found = self._jobs.get(project)
            if found is not None:
                found[1].set()
        return self.wait(project, CANCEL_WAIT_S)

    def forget(self, project: str) -> None:
        """The project is deleted; another one may get its name."""
        with self._lock:
            self._jobs.pop(project, None)

    def close(self) -> None:
        """Daemon shutdown: stop the agents and wait for their threads."""
        with self._lock:
            jobs = list(self._jobs.values())
        for _, cancel, _ in jobs:
            cancel.set()
        for _, _, thread in jobs:
            thread.join(SHUTDOWN_WAIT_S)

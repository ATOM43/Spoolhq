"""Auditing a project on the daemon (T151): ``services/audit`` in a worker thread, recorded in
the run log as a run of kind ``audit`` with one step per part. In the last one the planner's
agent reads; the run has its tokens, and no transcript, since that would say where the security
holes are and could hold a secret that only the scan knows.

Like a move of the plan (``moving.py``) an audit holds the project: it is refused while
something works there, and nothing starts until it is over. Only the end writes something, the
report; a cancelled audit, or one that a restart cut off, leaves none. Its worktree is the one
of the command check, which can't run at the same time and which the daemon's start removes.
"""

import copy
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from spoolhq.services.agents import AgentRunner
from spoolhq.services.audit import (
    PARTS,
    Look,
    NotMeasured,
    Part,
    PartName,
    Reading,
    Report,
    Stopped,
    audit,
    last_reports,
    read_choice,
    save_report,
    without_secrets,
)
from spoolhq.services.audit.choice import Choice
from spoolhq.services.git import (
    CHECKS_WORKTREE,
    GitError,
    detached_worktree,
    only_reading,
    run_git,
)
from spoolhq.services.planner import one_line
from spoolhq.services.projects import (
    NotConfirmed,
    Project,
    load_project,
    run_data_dir,
    settings_to_run,
)
from spoolhq.services.runloop import sandbox
from spoolhq.services.runloop.deleting import ProjectDeletions
from spoolhq.services.runloop.drafting import AgentNotReadyError, planner_runner
from spoolhq.services.runloop.model import (
    NotFoundError,
    RunActiveError,
    RunLoopError,
    record_step,
    user_errors,
)
from spoolhq.services.runloop.plan_record import close_failed, started
from spoolhq.services.runloop.prompting import folder_code_map, plan_notes
from spoolhq.services.runs import (
    Attempt,
    AttemptKind,
    AttemptStatus,
    RunKind,
    RunLog,
    RunLogError,
    RunRegistry,
    RunStatus,
    format_ts,
    utc_now,
)

logger = logging.getLogger(__name__)

CANCEL_WAIT_S = 15.0
SHUTDOWN_WAIT_S = 20.0
AUDITED = "it is being audited"
MAX_WISH = 2_000
STEP_OF = {"measured": "passed", "not_measured": "skipped", "failed": "failed"}


@dataclass
class AuditJob:
    project: str
    run_id: int
    started_at: str
    step: PartName = PARTS[0]
    """The part that is measured now; the last one once the job ended."""
    state: Literal["running", "succeeded", "failed", "cancelled"] = "running"
    error: str | None = None


@dataclass(frozen=True)
class _Work:
    job: AuditJob
    settings: Project
    refused: str | None
    commit: str
    choice: Choice
    reading: Reading | None
    run_log: RunLog
    attempt: Attempt
    cancel: threading.Event


def _settings(project: str, projects_dir: Path) -> tuple[Project, str | None]:
    """The settings, and why none of the commands may run: nobody confirmed them yet."""
    with user_errors():
        try:
            return settings_to_run(project, projects_dir=projects_dir), None
        except NotConfirmed as exc:
            return load_project(project, projects_dir=projects_dir), str(exc)


class AuditJobs:
    """Starts, reads and cancels the daemon's audits."""

    def __init__(
        self,
        registry: RunRegistry,
        deletions: ProjectDeletions,
        *,
        projects_dir: Path,
        worktrees_dir: Path,
        home: Path,
        runner: AgentRunner | None = None,
    ) -> None:
        """Without ``runner``, each project's ``agents.planner`` backend is used."""
        self._registry, self._deletions = registry, deletions
        self._projects_dir, self._worktrees_dir = projects_dir, worktrees_dir
        self._home, self._runner = home, runner
        self._lock = threading.Lock()
        self._jobs: dict[str, tuple[AuditJob, threading.Event, threading.Thread]] = {}
        deletions.forgets.append(self._forget)

    def start(
        self, project: str, *, wish: str | None = None, measure_only: bool = False
    ) -> AuditJob:
        """Start an audit of ``project``; RunLoopError with the reason if it can't. ``wish``:
        what bothers the user. With ``measure_only`` no agent is asked."""
        if wish and len(wish) > MAX_WISH:
            raise RunLoopError(f"What bothers you may have at most {MAX_WISH:,} characters")
        run_data = run_data_dir(project, self._projects_dir) if project else Path()
        if not project or not run_data.is_dir():
            raise NotFoundError(f"no project '{project}'")
        if not self._registry.hold(project, AUDITED):
            why = self._registry.why_held(project)
            raise RunActiveError(f"The project can't be audited now: {why}")
        try:
            self._deletions.settle(project)
            if what := self._deletions.busy(project):
                raise RunActiveError(what)
            return self._start(project, run_data, one_line(wish or ""), measure_only)
        except BaseException:
            self._registry.release(project)
            raise

    def _start(self, project: str, run_data: Path, wish: str, measure_only: bool) -> AuditJob:
        settings, refused = _settings(project, self._projects_dir)
        with user_errors():
            choice = read_choice(run_data)
        branch = f"refs/heads/{settings.default_branch}"
        found = run_git(["rev-parse", "--verify", "--quiet", branch], settings.repo_path)
        if found.returncode != 0:
            raise RunLoopError(f"'{settings.default_branch}' has no commit that could be audited")
        try:
            run_log = self._registry.open(run_data).run_log
        except RunLogError as exc:
            raise RunLoopError(str(exc)) from exc
        run = run_log.start_plan_run(RunKind.AUDIT)
        with started(run_log, run.id):
            attempt = run_log.start_attempt(run.id, AttemptKind.AUDIT)
            job, cancel = AuditJob(project, run.id, run.started_at), threading.Event()
            commit = found.stdout.strip()
            reading = None
            if not measure_only:
                reading = self._reading(settings, run_data, run_log, attempt, cancel)
                reading.wish = without_secrets(wish) or None
            work = _Work(job, settings, refused, commit, choice, reading, run_log, attempt, cancel)
            thread = threading.Thread(
                target=self._work, args=(work,), name=f"audit-{project}", daemon=True
            )
            with self._lock:
                thread.start()
                self._jobs[project] = (job, cancel, thread)
            return copy.deepcopy(job)

    def _reading(
        self,
        settings: Project,
        run_data: Path,
        run_log: RunLog,
        attempt: Attempt,
        cancel: threading.Event,
    ) -> Reading:
        def runner() -> AgentRunner:
            try:
                return planner_runner(settings, self._runner, self._home, "read the code")
            except AgentNotReadyError as exc:
                raise NotMeasured(str(exc)) from exc

        def code_map(folder: Path) -> str | None:
            say = plan_notes(run_log, attempt)
            return folder_code_map(
                settings, run_data, self._home, say=say, folder=folder, cancel=cancel
            )

        return Reading(runner, code_map)

    def _work(self, work: _Work) -> None:
        job, error, report = work.job, None, None
        state: Literal["succeeded", "failed", "cancelled"] = "failed"
        try:
            report = self._measure(work)
            if work.cancel.is_set():
                raise Stopped
            report = save_report(run_data_dir(job.project, self._projects_dir), report)
            state = "succeeded"
        except Stopped:
            state = "cancelled"
        except (GitError, OSError) as exc:
            error = f"Couldn't audit the last commit: {exc}"
        except Exception as exc:  # noqa: BLE001 - its text may hold what was read
            logger.error(
                "the audit failed", extra={"project": job.project, "error": type(exc).__name__}
            )
            error = f"Unexpected error ({type(exc).__name__})"
        try:
            self._record(work, state, report, error)
        except Exception as exc:
            logger.exception("cannot record the audit", extra={"project": job.project})
            why = f"the end couldn't be recorded ({type(exc).__name__})"
            close_failed(work.run_log, job.run_id, why)
        # First, so that whoever sees that the audit ended can start something.
        self._registry.release(job.project)
        with self._lock:
            job.state, job.error = state, error

    def _measure(self, work: _Work) -> Report:
        job, settings = work.job, work.settings

        def on_part(name: PartName, part: Part | None) -> None:
            if part is None:
                with self._lock:
                    job.step = name
            state = "running" if part is None else STEP_OF[part.state]
            record_step(work.run_log, job.run_id, name, state, work.attempt)

        path = self._worktrees_dir.expanduser() / job.project / CHECKS_WORKTREE
        # The repository's own filters would run when its files are written there.
        with (
            only_reading(settings.repo_path),
            detached_worktree(settings.repo_path, path, work.commit) as worktree,
        ):
            run_data = run_data_dir(job.project, self._projects_dir)
            look = Look(
                worktree,
                work.commit,
                settings,
                run_data,
                self._home,
                sandbox.gate_sandbox(settings, self._home),
                refused=work.refused,
                cancel=work.cancel,
                reading=work.reading,
                before=next(iter(last_reports(run_data)), None),
                choice=work.choice,
            )
            return audit(look, on_part, lambda: format_ts(utc_now()))

    @staticmethod
    def _record(work: _Work, state: str, report: Report | None, error: str | None) -> None:
        statuses = {
            "succeeded": (AttemptStatus.APPROVED, RunStatus.DONE),
            "cancelled": (AttemptStatus.CANCELLED, RunStatus.CANCELLED),
            "failed": (AttemptStatus.ERROR, RunStatus.BLOCKED),
        }
        attempt, run = statuses[state]
        reason = error or "cancelled"
        if state == "succeeded" and report is not None:
            count = len(report.findings) + sum(map(len, report.left_out.values()))
            reason = f"{count} finding{'' if count == 1 else 's'}"
        if work.reading and (used := work.reading.used):
            work.run_log.record_usage(
                work.attempt.id,
                used.input_tokens,
                used.output_tokens,
                used.cost_micro_usd,
                used.cache_read_tokens,
            )
        work.run_log.finish_attempt(work.attempt.id, attempt)
        work.run_log.set_run_status(work.job.run_id, run, reason)

    def latest(self, project: str) -> AuditJob | None:
        """A copy of the project's last job since the daemon started, as it is now."""
        with self._lock:
            found = self._jobs.get(project)
            return copy.deepcopy(found[0]) if found else None

    def wait(self, project: str, timeout: float | None = None) -> AuditJob:
        """The last job, once its thread ended or after ``timeout``; NotFoundError without one."""
        with self._lock:
            found = self._jobs.get(project)
        if found is None:
            raise NotFoundError(f"'{project}' was not audited since SpoolHQ started")
        found[2].join(timeout)
        with self._lock:
            return copy.deepcopy(found[0])

    def cancel(self, project: str) -> AuditJob:
        """Stop the job and wait (up to 15 s) for it to end; an ended one stays as it is."""
        with self._lock:
            found = self._jobs.get(project)
            if found is not None:
                found[1].set()
        return self.wait(project, CANCEL_WAIT_S)

    def _forget(self, project: str) -> None:
        with self._lock:
            self._jobs.pop(project, None)

    def close(self) -> None:
        """Daemon shutdown: stop the audits and wait for their threads."""
        with self._lock:
            jobs = list(self._jobs.values())
        for _, cancel, _ in jobs:
            cancel.set()
        for _, _, thread in jobs:
            thread.join(SHUTDOWN_WAIT_S)

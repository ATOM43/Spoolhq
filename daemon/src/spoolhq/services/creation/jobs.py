"""The daemon's creation jobs: each runs on its own thread and is kept in memory for an
hour after it ends (DECISIONS 337)."""

import copy
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from spoolhq.core.config import AgentDefaults
from spoolhq.services.creation.job import Job, Runner
from spoolhq.services.creation.request import CreateProject, CreationError, check_request

KEEP_S = 3600.0
CANCEL_WAIT_S = 15.0


class UnknownJobError(Exception):
    pass


class CreationJobs:
    def __init__(
        self,
        *,
        projects_dir: Path,
        worktrees_dir: Path,
        home: Path,
        clock: Callable[[], float] = time.monotonic,
        deleting: Callable[[str], bool] = lambda project: False,
        add_plan: Callable[[str], None] | None = None,
    ) -> None:
        """``deleting`` says whether an old project of that name is still being deleted;
        ``add_plan`` is the ``Runner``'s."""
        self._add_plan = add_plan
        self._deleting = deleting
        self.projects_dir, self.worktrees_dir, self.home = projects_dir, worktrees_dir, home
        self._clock = clock
        self._lock = threading.Lock()
        self._jobs: dict[str, tuple[Job, threading.Event, threading.Thread]] = {}

    def _prune(self) -> None:
        now = self._clock()
        for job_id, (job, _, _) in list(self._jobs.items()):
            if job.ended_at is not None and now - job.ended_at > KEEP_S:
                del self._jobs[job_id]

    def start(self, request: CreateProject, agents: AgentDefaults | None = None) -> Job:
        """Check ``request`` (CreationError before anything starts) and start its job."""
        checked = check_request(
            request,
            projects_dir=self.projects_dir,
            worktrees_dir=self.worktrees_dir,
            home=self.home,
            agents=agents,
        )
        if self._deleting(request.name):  # its folder is gone, so check_request passed
            raise CreationError("name", "The project with this name is still being deleted")
        with self._lock:
            self._prune()
            if any(
                job.project == request.name and job.state == "running"
                for job, _, _ in self._jobs.values()
            ):
                raise CreationError("name", "A project with this name is being created")
            job = Job.of(uuid.uuid4().hex, request)
            cancel = threading.Event()
            runner = Runner(
                job,
                checked,
                projects_dir=self.projects_dir,
                worktrees_dir=self.worktrees_dir,
                cancel=cancel,
                lock=self._lock,
                add_plan=self._add_plan,
            )
            thread = threading.Thread(target=runner.run, name=f"create-{job.id}", daemon=True)
            self._jobs[job.id] = (job, cancel, thread)
            try:
                thread.start()
            except BaseException:
                del self._jobs[job.id]  # or the name would count as being created for ever
                raise
            return copy.deepcopy(job)

    def get(self, job_id: str) -> Job:
        """A copy of the job as it is now."""
        with self._lock:
            self._prune()
            found = self._jobs.get(job_id)
            if found is None:
                raise UnknownJobError(f"no job {job_id!r}")
            return copy.deepcopy(found[0])

    def running(self, project: str) -> str | None:
        """The id of the running job creating ``project``, if any."""
        with self._lock:
            return next(
                (
                    job.id
                    for job, _, _ in self._jobs.values()
                    if job.project == project and job.state == "running"
                ),
                None,
            )

    def left_behind(self) -> list[Job]:
        """Copies of the ended jobs whose rollback couldn't delete everything."""
        with self._lock:
            self._prune()
            return [
                copy.deepcopy(job)
                for job, _, _ in self._jobs.values()
                if job.rollback is not None and job.rollback.left
            ]

    def dismiss(self, job_id: str) -> None:
        """Forget an ended job (its left-behind paths stop being listed); a running job
        stays."""
        with self._lock:
            found = self._jobs.get(job_id)
            if found is None:
                raise UnknownJobError(f"no job {job_id!r}")
            if found[0].state != "running":
                del self._jobs[job_id]

    def wait(self, job_id: str, timeout: float | None = None) -> Job:
        with self._lock:
            found = self._jobs.get(job_id)
        if found is None:
            raise UnknownJobError(f"no job {job_id!r}")
        found[2].join(timeout)
        return self.get(job_id)

    def cancel(self, job_id: str) -> Job:
        """Stop the job and wait (up to 15 s) for its rollback; a ``complete`` one only skips
        the check of its commands. A job that ended stays, and one that ``can_cancel`` says no
        for goes on."""
        with self._lock:
            found = self._jobs.get(job_id)
            if found is None:
                raise UnknownJobError(f"no job {job_id!r}")
            if found[0].can_cancel:
                found[1].set()
        return self.wait(job_id, CANCEL_WAIT_S)

    def close(self) -> None:
        """Cancel every running job and wait for its rollback."""
        with self._lock:
            running = [job.id for job, _, _ in self._jobs.values() if job.state == "running"]
        for job_id in running:
            self.cancel(job_id)

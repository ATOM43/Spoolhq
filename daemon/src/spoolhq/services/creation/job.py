"""One project creation, step by step, with rollback of only what it created.

Steps of a new project: create the workspace, prepare the repo (Copier or ``git init``),
check the stack commands through the gates, make the initial commit (and push it, with a
remote), put the plan into the repository. Existing code: create the workspace, put the plan
into the repository, check the commands (``checks.py``). Those last two can fail without
taking the project back. A repository that has a plan has one step only: open it. Every path
the job creates is recorded as it is created; on a failure or cancel exactly those are
deleted, newest first, without following symlinks. An empty folder that existed keeps
existing, emptied of what the job wrote.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import spoolhq
from spoolhq.services.creation.checks import (
    GATE_MESSAGES,
    NO_COPY,
    check_each,
    check_last_commit,
)
from spoolhq.services.creation.request import HAS_COMMITS, Checked, CreateProject, Source
from spoolhq.services.gates import GateStatus
from spoolhq.services.git import (
    DirtyRepoError,
    GitError,
    PushResult,
    RemoteError,
    commit_staged,
    default_branch_sha,
    only_reading,
    push,
    remote_branch,
    remove_path,
    run_git,
)
from spoolhq.services.moving import FIRST, MoveRefused, move_plan
from spoolhq.services.projects import (
    Commands,
    ProjectError,
    init_project,
    open_repository,
    run_data_dir,
)
from spoolhq.services.projects.stayed import keep_stayed
from spoolhq.services.runs import RunLog, RunLogError
from spoolhq.services.templates import (
    TemplateError,
    check_safe,
    contract_settings,
    init_repo,
    load_contract,
    open_template,
    render,
)

StepState = Literal["pending", "running", "passed", "failed", "skipped"]
JobState = Literal["running", "succeeded", "failed", "cancelled"]
STEPS = (
    ("workspace", "Create workspace"),
    ("repo", "Prepare repo"),
    ("commands", "Check commands"),
    ("commit", "Initial commit"),
)
PUSHED_COMMIT = ("commit", "Initial commit and push")
PLAN_STEP = ("plan", "Put the plan into the repository")
OPEN_STEP = ("open", "Open the plan")
COMMANDS_STEP = STEPS[2]
OPTIONAL_COMMANDS = ("format", "format_check", "smoke", "start", "lock")
"""Copied from the template's contract into ``project.yaml``; never checked here."""
EMPTY_COMMIT_MESSAGE = "Initial commit (SpoolHQ)"
BASELINE_MESSAGE = "Your tests fail before any change: {command}"
CHECK_STOPPED = "The check was stopped"
HAD_CHANGES = "the repository had uncommitted changes."
"""Why the plan stayed, as the project says it later; the job's own message names the files."""

logger = logging.getLogger(__name__)


@dataclass
class Step:
    name: str
    title: str
    state: StepState = "pending"
    duration_s: float | None = None
    passed: list[str] = field(default_factory=list)
    """For ``commands``: the gates that passed so far, in order."""
    failed: list[str] = field(default_factory=list)
    """For ``commands`` of existing code: the gates that didn't, which undoes nothing."""
    message: str | None = None
    """For a failure: what failed. For a skipped ``plan`` or ``commands``: why."""
    output: str | None = None
    """For a failure, also of a skipped ``commands``: the trimmed output or error."""
    field: str | None = None
    """For a failure: the request field that caused it, like ``commands.test``."""


@dataclass
class Rollback:
    removed: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    """Paths that couldn't be deleted and are still there."""


@dataclass
class Job:
    id: str
    project: str
    source: Source
    state: JobState = "running"
    can_cancel: bool = True
    """False while a cancel would change nothing: something is on GitHub or in the user's
    repository."""
    complete: bool = False
    """The project is there and stays. A cancel only skips the check of the commands; before
    that it undoes everything."""
    steps: list[Step] = field(default_factory=lambda: [Step(*step) for step in STEPS])
    rollback: Rollback | None = None
    ended_at: float | None = None
    """``time.monotonic()`` when it ended."""

    @classmethod
    def of(cls, job_id: str, request: CreateProject) -> "Job":
        """The job of ``request``, with the steps it has."""
        steps = list(STEPS)
        if request.source == "plan":
            steps = [OPEN_STEP]
        elif request.source == "existing":
            steps = [STEPS[0]]
        elif request.git_remote is not None:
            steps[-1] = PUSHED_COMMIT
        if request.source != "plan" and request.plan == "repository":
            steps.append(PLAN_STEP)
        if request.source == "existing":
            steps.append(COMMANDS_STEP)
        return cls(job_id, request.name, request.source, steps=[Step(*step) for step in steps])


class _Failed(Exception):
    def __init__(self, message: str, field: str | None, output: str | None = None) -> None:
        super().__init__(message)
        self.message, self.field, self.output = message, field, output


class _Cancelled(Exception):
    pass


Created = list[tuple[Path, Literal["path", "contents", "empty_dir"]]]
"""``path``: delete it; ``contents``: a folder that existed empty, delete what's in it;
``empty_dir``: delete the folder only if it is still empty."""


def roll_back(created: Created) -> Rollback:
    """Delete what the job recorded, newest first, never following a symlink."""
    outcome = Rollback()
    for path, kind in reversed(created):
        targets = [path]
        if kind == "contents":
            targets = list(path.iterdir()) if path.is_dir() and not path.is_symlink() else []
        for target in targets:
            try:
                if kind != "empty_dir":
                    remove_path(target)
                elif target.is_dir() and not any(target.iterdir()):
                    target.rmdir()
                else:
                    continue  # another project is in it now
            except OSError:
                logger.warning("rollback left a path", extra={"path": str(target)})
                outcome.left.append(str(target))
                continue
            outcome.removed.append(str(target))
    return outcome


class Runner:
    """Runs one job's steps; ``lock`` guards ``job`` against readers on other threads."""

    def __init__(
        self,
        job: Job,
        checked: Checked,
        *,
        projects_dir: Path,
        worktrees_dir: Path,
        cancel: threading.Event,
        lock: threading.Lock,
        add_plan: Callable[[str], None] | None = None,
    ) -> None:
        """``add_plan`` puts a project's plan into its repository, or raises MoveRefused; the
        daemon has its own, which holds the project meanwhile."""
        self.job, self.checked, self.projects_dir = job, checked, projects_dir
        self.worktrees_dir = worktrees_dir
        self.cancel, self.lock = cancel, lock
        self.add_plan = add_plan or self._move_plan
        self.created: Created = []
        self.template_ref = checked.template_ref
        self.template_name = checked.request.template
        """For a git template, the commit step 1 read, so step 2 renders the same one."""

    def _step(self, name: str) -> Step:
        return next(step for step in self.job.steps if step.name == name)

    def _set(self, step: Step, **changes: object) -> None:
        with self.lock:
            for key, value in changes.items():
                setattr(step, key, value)

    def run(self) -> None:
        """All steps; on a failure, cancel or interrupt, roll back and end the job."""
        current: Step | None = None
        started = 0.0
        try:
            for step in self.job.steps:
                if self.cancel.is_set():
                    raise _Cancelled
                current, started = step, time.monotonic()
                self._set(step, state="running")
                skipped = getattr(self, f"_{step.name}")()
                state = "skipped" if skipped else "passed"
                self._set(step, state=state, duration_s=round(time.monotonic() - started, 3))
                current = None
            self._end("succeeded")
        except _Cancelled:
            self._fail(current, started, "Cancelled", None, None)
            self._end("cancelled", roll_back(self.created))
        except _Failed as exc:
            self._fail(current, started, exc.message, exc.field, exc.output)
            self._end("cancelled" if self.cancel.is_set() else "failed", roll_back(self.created))
        except BaseException as exc:
            logger.exception("project creation failed", extra={"project": self.job.project})
            self._fail(current, started, "Unexpected error", None, str(exc))
            self._end("failed", None if self.job.complete else roll_back(self.created))
            if not isinstance(exc, Exception):
                raise

    def _fail(
        self, step: Step | None, started: float, message: str, field: str | None, out: str | None
    ) -> None:
        if step is not None:
            duration = round(time.monotonic() - started, 3)
            self._set(
                step, state="failed", duration_s=duration, message=message, field=field, output=out
            )

    def _end(self, state: JobState, rollback: Rollback | None = None) -> None:
        with self.lock:
            self.job.state, self.job.rollback = state, rollback
            self.job.ended_at = time.monotonic()

    # --- steps: each returns True when it was skipped ---------------------------------

    def _make_projects_dir(self) -> None:
        if not self.projects_dir.exists():
            self.projects_dir.mkdir(parents=True)
            self.created.append((self.projects_dir, "empty_dir"))

    def _workspace(self) -> bool:
        request, checked = self.checked.request, self.checked
        self._make_projects_dir()
        template, description, extra = None, None, checked.settings()
        commands = dict(checked.commands)
        if request.template is not None:
            try:
                with open_template(request.template, self.template_ref) as found:
                    contract = load_contract(found.root, found.label)
            except TemplateError as exc:
                raise _Failed("Couldn't read the template", "template", str(exc)) from exc
            if found.kind == "git":
                self.template_ref = found.ref
            template = {"name": contract.name, "source": found.source, "ref": found.ref}
            self.template_name = contract.name
            description = contract.description
            extra |= contract_settings(contract)  # the request sets neither section
            # The checked gates come from the request; these only from the template.
            for name in OPTIONAL_COMMANDS:
                if value := getattr(contract.commands, name):
                    commands[name] = value
        try:
            result = init_project(
                request.name,
                checked.repo,
                projects_dir=self.projects_dir,
                branch=checked.branch,
                remote=request.git_remote,
                commands=commands,
                template=template,
                template_description=description,
                extra=extra,
                check_repo=request.source == "existing",
            )
        except ProjectError as exc:
            raise _Failed("Couldn't create the project workspace", "name", str(exc)) from exc
        self.created.append((result.path, "path"))
        return False

    def _repo(self) -> bool:
        request, repo = self.checked.request, self.checked.repo
        if self.checked.repo_existed:
            self.created.append((repo, "contents"))
        else:
            repo.mkdir()
            self.created.append((repo, "path"))
        if request.source == "empty":
            try:
                run_git(
                    ["init", "--quiet", f"--initial-branch={self.checked.branch}"], repo
                ).check()
            except GitError as exc:
                raise _Failed("git init failed", "repo_path", str(exc)) from exc
            return False
        assert request.template is not None  # noqa: S101 - checked by check_request
        try:
            with open_template(request.template, self.template_ref) as template:
                check_safe(template.root, template.label)
                render(template, repo, request.name)
        except TemplateError as exc:
            raise _Failed("Couldn't generate the project", "template", str(exc)) from exc
        return False

    def _commands(self) -> bool:
        commands = self.checked.commands
        if self.checked.request.source == "existing":
            return self._check_afterwards()
        if not commands:
            return True
        step = self._step("commands")
        for result in check_each(commands, self.checked.repo, self.cancel):
            if result.status is not GateStatus.PASSED:
                message = GATE_MESSAGES[result.status].format(gate=result.name)
                raise _Failed(message, f"commands.{result.name}", result.excerpt)
            self._set(step, passed=[*step.passed, result.name])
        if self.cancel.is_set():
            raise _Cancelled
        return False

    def _check_afterwards(self) -> bool:
        """Existing code's own commands, on its last commit. The project is complete, so
        whatever goes wrong undoes nothing."""
        self._keep(can_cancel=True)
        request, checked, step = self.checked.request, self.checked, self._step("commands")
        if not checked.commands:
            return True
        said: list[str] = []
        try:
            for result in check_last_commit(
                request.name,
                checked.repo,
                checked.branch,
                checked.commands,
                current=Commands(**checked.commands),
                projects_dir=self.projects_dir,
                worktrees_dir=self.worktrees_dir,
                cancel=self.cancel,
            ):
                if result.status is GateStatus.PASSED:
                    self._set(step, passed=[*step.passed, result.gate])
                    continue
                message = GATE_MESSAGES[result.status].format(gate=result.gate)
                if result.status is GateStatus.FAILED and result.gate == "test":
                    message = BASELINE_MESSAGE.format(command=result.command)
                said.append(message)
                failed = [*step.failed, result.gate]
                self._set(step, failed=failed, output=step.output or result.output)
        except (GitError, OSError) as exc:
            said.append(f"{NO_COPY}: {exc}")
        except Exception:
            logger.exception("checking the commands failed", extra={"project": request.name})
            said.append("Unexpected error")
        if self.cancel.is_set():
            said.append(CHECK_STOPPED)
        self._set(step, message="\n".join(said) or None)
        return bool(said)

    def _commit(self) -> bool:
        request, repo = self.checked.request, self.checked.repo
        try:
            if request.source == "empty":
                commit_staged(repo, EMPTY_COMMIT_MESSAGE, allow_empty=True)
            else:
                message = f"chore: generate from {self.template_name} {spoolhq.__version__}"
                init_repo(repo, self.checked.branch, message)
        except GitError as exc:
            raise _Failed("Couldn't make the initial commit", "repo_path", str(exc)) from exc
        if request.git_remote is not None:
            self._push(request.git_remote)
        return False

    def _no_way_back(self) -> None:
        """From here on a cancel changes nothing."""
        with self.lock:
            if self.cancel.is_set():
                raise _Cancelled
            self.job.can_cancel = False

    def _keep(self, *, can_cancel: bool) -> None:
        """The project is complete, so nothing undoes it any more."""
        with self.lock:
            if self.cancel.is_set():
                raise _Cancelled
            self.job.complete, self.job.can_cancel = True, can_cancel

    def _push(self, url: str) -> None:
        """The first commit, so that the first ticket can be delivered. Never forced."""
        repo, branch = self.checked.repo, self.checked.branch
        self._no_way_back()
        try:
            sha = default_branch_sha(repo, branch)
            try:
                moved = push(repo, url, sha, f"refs/heads/{branch}") is PushResult.MOVED
            except RemoteError:  # perhaps only the answer was lost
                if remote_branch(repo, url, branch) != sha:
                    raise
                moved = False
        except GitError as exc:
            raise _Failed("Couldn't push the initial commit", "git_remote", str(exc)) from exc
        if moved:
            raise _Failed(HAS_COMMITS, "git_remote")

    def _plan(self) -> bool:
        """The project is complete without this step, so whatever goes wrong undoes nothing."""
        self._keep(can_cancel=False)
        later = None
        try:
            self.add_plan(self.job.project)
        except MoveRefused as exc:
            why = str(exc)
            later = HAD_CHANGES if isinstance(exc.__cause__, DirtyRepoError) else None
        except Exception:
            logger.exception("adding the plan failed", extra={"project": self.job.project})
            why = "Unexpected error"
        else:
            return False
        self._set(self._step("plan"), message=why)
        try:
            keep_stayed(run_data_dir(self.job.project, self.projects_dir), later or why)
        except OSError as exc:  # only the line in the project is missing
            extra = {"project": self.job.project, "error": str(exc)}
            logger.warning("cannot keep why the plan stayed", extra=extra)
        return True

    def _move_plan(self, project: str) -> None:
        try:
            with RunLog(run_data_dir(project, self.projects_dir), daemon_instance="cli") as log:
                move_plan(
                    project,
                    "repository",
                    projects_dir=self.projects_dir,
                    run_log=log,
                    message=FIRST,
                )
        except RunLogError as exc:
            raise MoveRefused(str(exc)) from exc

    def _open(self) -> bool:
        """The project of a repository that has a plan. Nothing in it runs."""
        request, checked = self.checked.request, self.checked
        self._make_projects_dir()
        try:
            with only_reading(checked.repo):
                path = open_repository(
                    request.name,
                    checked.repo,
                    projects_dir=self.projects_dir,
                    branch=checked.branch,
                    remote=request.git_remote,
                    extra=checked.settings(),
                )
        except ProjectError as exc:
            raise _Failed("The plan can't be opened", "repo_path", str(exc)) from exc
        self.created.append((path, "path"))
        return False

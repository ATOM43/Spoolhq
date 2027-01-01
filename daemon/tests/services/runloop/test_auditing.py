"""Audit jobs on the daemon: the job's life and its ``audit`` run, the refusals in both
directions, a cancel and a restart."""

import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.audit import PARTS, last_reports
from spoolhq.services.creation import CheckRefused, CommandChecks
from spoolhq.services.git import CHECKS_WORKTREE, WorktreeManager, recover_worktrees
from spoolhq.services.moving import MoveRefused
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import (
    AuditJob,
    AuditJobs,
    NotFoundError,
    PlanMoves,
    RunActiveError,
    RunLoopError,
)
from spoolhq.services.runloop.auditing import AUDITED
from spoolhq.services.runs import AttemptKind, EventKind, RunKind, RunRegistry, RunStatus
from tests.conftest import commit_file, fake_tool_cmd, run_git
from tests.repo_plan import make_repo_project, snapshot
from tests.services.audit.conftest import AWS

pytestmark = pytest.mark.integration
PASS = fake_tool_cmd("pass")
SLEEP = fake_tool_cmd("sleep")


class Work:
    """Stands in for everything that can work on a project: ``busy`` is what goes on."""

    def __init__(self) -> None:
        self.busy: str | None = None
        self.forgets: list[Callable[[str], None]] = []

    def settle(self, project: str) -> None: ...

    def __call__(self, project: str) -> str | None:
        return self.busy


class World:
    def __init__(self, workspace: Path, repo: Path, home: Path, tmp_path: Path) -> None:
        self.workspace, self.repo, self.home = workspace, repo, home
        self.projects_dir, self.worktrees = workspace.parent, tmp_path / "wt"
        self.registry = RunRegistry("test-instance")
        self.work = Work()
        deletions: Any = type("Deletions", (), {})()
        deletions.busy, deletions.settle = self.work, self.work.settle
        deletions.forgets = self.work.forgets
        self.jobs = AuditJobs(
            self.registry,
            deletions,
            projects_dir=self.projects_dir,
            worktrees_dir=self.worktrees,
            home=home,
        )

    def commands(self, **commands: str | None) -> None:
        project = load_project("demo", projects_dir=self.projects_dir)
        for name, command in commands.items():
            setattr(project.commands, name, command)
        save_project(project, projects_dir=self.projects_dir)

    def until(self, step: str) -> AuditJob:
        for _ in range(1_000):
            job = self.jobs.latest("demo")
            assert job is not None
            if job.step == step:
                return job
            time.sleep(0.02)
        raise AssertionError(f"the audit never came to {step}")

    def worktree_list(self) -> list[str]:
        return run_git(self.repo, "worktree", "list").splitlines()


@pytest.fixture
def world(run_project: Path, git_repo: Path, home: Path, tmp_path: Path) -> Iterator[World]:
    commit_file(git_repo, "app.py", f'k = "{AWS}"\n', "code")
    made = World(run_project, git_repo, home, tmp_path)
    yield made
    made.jobs.close()
    made.registry.close()


def test_a_job_leaves_a_report_and_nothing_else(world: World) -> None:
    before = snapshot(world.repo), world.worktree_list()
    started = world.jobs.start("demo")
    assert (started.state, started.step) == ("running", "files")
    done = world.jobs.wait("demo", 60)
    assert (done.state, done.error, done.step) == ("succeeded", None, "coverage")
    assert (snapshot(world.repo), world.worktree_list()) == before
    assert not (world.worktrees / "demo").exists()
    (report,) = last_reports(world.workspace)
    assert report.number == 1 and report.commit == run_git(world.repo, "rev-parse", "main").strip()
    assert {item.kind for item in report.findings} == {"secret", "no_tests"}

    run_log = world.registry.get("demo").run_log
    run = run_log.get_run(done.run_id)
    assert (run.kind, run.ticket_id, run.status, run.reason) == (
        RunKind.AUDIT,
        "audit",
        RunStatus.DONE,
        "2 findings",
    )
    (attempt,) = run_log.list_attempts(run.id)
    assert (attempt.kind, attempt.backend, attempt.dir) == (
        AttemptKind.AUDIT,
        None,
        "runs/audit/001",
    )
    assert attempt.input_tokens + attempt.output_tokens == 0
    events = run_log.events_since(0)
    steps = [(e.payload["step"], e.payload["state"]) for e in events if e.kind is EventKind.STEP]
    assert steps[::2] == [(name, "running") for name in PARTS]
    assert dict(steps[1::2])["cycles"] == "skipped" and dict(steps[1::2])["files"] == "passed"
    assert AWS not in json.dumps([event.payload for event in events])
    for path in world.workspace.rglob("*"):
        assert not path.is_file() or AWS.encode() not in path.read_bytes()


def test_the_next_audit_can_start_as_soon_as_one_ended(world: World) -> None:
    for number in (1, 2):
        world.jobs.start("demo")
        while (job := world.jobs.latest("demo")) is not None and job.state == "running":
            time.sleep(0.005)
        assert last_reports(world.workspace)[0].number == number


def test_an_unconfirmed_plan_runs_no_command(
    git_repo: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    marker = tmp_path / "ran"
    command = json.dumps(fake_tool_cmd("marker", marker.as_posix()))
    plan = f"commands: {{install: {command}, lint: {command}, test: {command}}}\n"
    workspace = make_repo_project(git_repo, projects_dir, {"project.yaml": plan})
    world = World(workspace, git_repo, home, tmp_path)
    world.jobs.start("demo")
    assert world.jobs.wait("demo", 60).state == "succeeded"
    (report,) = last_reports(workspace)
    assert report.part("files").state == "measured"
    for part in (report.part("install"), report.part("lint")):
        assert part.state == "not_measured" and "confirm" in (part.reason or "")
    assert not marker.exists()
    world.registry.close()


def test_what_works_on_the_project_comes_first(world: World) -> None:
    world.work.busy = "Cancel the run first"
    with pytest.raises(RunActiveError, match="^Cancel the run first$"):
        world.jobs.start("demo")
    world.work.busy = None
    assert world.registry.hold("demo", "the plan is being moved")
    with pytest.raises(RunActiveError, match="can't be audited now: the plan is being moved"):
        world.jobs.start("demo")
    world.registry.release("demo")
    with pytest.raises(NotFoundError):
        world.jobs.start("nobody")
    world.jobs.start("demo")  # nothing that was refused holds the project


def test_a_branch_without_a_commit(world: World) -> None:
    run_git(world.repo, "checkout", "--quiet", "--orphan", "empty")
    run_git(world.repo, "branch", "-D", "main")
    with pytest.raises(RunLoopError, match="'main'"):
        world.jobs.start("demo")
    assert world.registry.why_held("demo") is None


def test_while_it_goes_on_nothing_else_starts(world: World, tmp_path: Path) -> None:
    world.commands(lint=SLEEP)
    world.jobs.start("demo")
    world.until("lint")
    assert world.registry.why_held("demo") == AUDITED
    with pytest.raises(RunActiveError, match=AUDITED):
        world.jobs.start("demo")
    with pytest.raises(MoveRefused, match=AUDITED):
        moves: Any = PlanMoves(world.registry, world.projects_dir, None)  # type: ignore[arg-type]
        moves.move("demo", "repository")
    checks = CommandChecks(
        projects_dir=world.projects_dir,
        worktrees_dir=world.worktrees,
        blocked=world.registry.why_held,
    )
    with pytest.raises(CheckRefused, match=AUDITED):
        checks.start("demo")
    assert world.jobs.cancel("demo").state == "cancelled"
    assert world.registry.why_held("demo") is None


@pytest.mark.parametrize("step", ["install", "lint", "tests"])
def test_a_cancelled_audit_leaves_nothing(world: World, step: str) -> None:
    command = {"install": "install", "lint": "lint", "tests": "test"}[step]
    world.commands(**{command: SLEEP})
    world.jobs.start("demo")
    world.until(step)
    job = world.jobs.cancel("demo")
    assert (job.state, job.error) == ("cancelled", None)
    assert last_reports(world.workspace) == [] and len(world.worktree_list()) == 1
    run = world.registry.get("demo").run_log.get_run(job.run_id)
    assert run.status is RunStatus.CANCELLED


def test_a_restart_in_the_middle_leaves_nothing(world: World) -> None:
    """What a daemon finds that was killed during an audit."""
    run_log = world.registry.open(world.workspace).run_log
    run = run_log.start_plan_run(RunKind.AUDIT)
    run_log.start_attempt(run.id, AttemptKind.AUDIT)
    path = world.worktrees / "demo" / CHECKS_WORKTREE
    run_git(world.repo, "worktree", "add", "--quiet", "--detach", str(path), "main")
    world.registry.close()
    registry = RunRegistry.start(world.projects_dir, daemon_instance="next")
    assert registry.get("demo").run_log.get_run(run.id).status is RunStatus.INTERRUPTED
    registry.close()
    recover_worktrees(WorktreeManager(world.repo, "demo", "main", world.worktrees), lambda _: False)
    assert len(world.worktree_list()) == 1 and last_reports(world.workspace) == []


def test_an_error_ends_the_job(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> None:
        raise ValueError(AWS)

    monkeypatch.setattr("spoolhq.services.runloop.auditing.audit", broken)
    world.jobs.start("demo")
    job = world.jobs.wait("demo", 60)
    assert (job.state, job.error) == ("failed", "Unexpected error (ValueError)")
    assert world.registry.why_held("demo") is None and last_reports(world.workspace) == []
    world.work.forgets[0]("demo")
    assert world.jobs.latest("demo") is None
    with pytest.raises(NotFoundError):
        world.jobs.cancel("demo")


def test_closing_stops_it(world: World) -> None:
    world.commands(install=SLEEP)
    world.jobs.start("demo")
    world.until("install")
    world.jobs.close()
    job = world.jobs.latest("demo")
    assert job is not None and job.state == "cancelled"

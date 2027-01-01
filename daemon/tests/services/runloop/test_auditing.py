"""Audit jobs on the daemon: the job's life and its ``audit`` run, the refusals in both
directions, a cancel and a restart."""

import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import AgentRunner, FakeRunner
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
from tests.conftest import DASHBOARD_PLAN, commit_file, fake_tool_cmd, run_git
from tests.repo_plan import make_repo_project, snapshot
from tests.services.audit.conftest import AWS, TOKEN, reader, said
from tests.services.runloop.test_drafting import NotReady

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
    def __init__(
        self,
        workspace: Path,
        repo: Path,
        home: Path,
        tmp_path: Path,
        runner: AgentRunner | None = None,
    ) -> None:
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
            runner=runner or NotReady(DASHBOARD_PLAN),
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
    assert (done.state, done.error, done.step) == ("succeeded", None, "read")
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


def test_an_unconfirmed_plan_runs_no_command_and_no_agent(
    git_repo: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    marker = tmp_path / "ran"
    command = json.dumps(fake_tool_cmd("marker", marker.as_posix()))
    plan = f"commands: {{install: {command}, lint: {command}, test: {command}}}\n"
    workspace = make_repo_project(git_repo, projects_dir, {"project.yaml": plan})
    commit_file(git_repo, "app.py", "x = 1\n", "code")
    runner = reader(tmp_path, said())
    world = World(workspace, git_repo, home, tmp_path, runner)
    world.jobs.start("demo")
    assert world.jobs.wait("demo", 60).state == "succeeded"
    (report,) = last_reports(workspace)
    assert report.part("files").state == "measured"
    assert runner.calls == []
    for part in (report.part("install"), report.part("lint"), report.part("read")):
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


ANSWER = said(
    {
        "kind": "security",
        "severity": "high",
        "file": "app.py",
        "line": 1,
        "quote": f'k = "{AWS}"',
        "text": f"The key {AWS} is in the code.",
    }
)


def state(world: World) -> object:
    git = [
        run_git(world.repo, *args)
        for args in (("for-each-ref",), ("ls-files", "-s"), ("status", "--porcelain"))
    ]
    return snapshot(world.repo), git, world.worktree_list()


def kept(world: World) -> str:
    """Everything of the project on this machine, the run log with its events too."""
    log = world.registry.get("demo").run_log
    files = [path.read_bytes() for path in world.workspace.rglob("*") if path.is_file()]
    return b"".join(files).decode("utf-8", "replace") + str(log.events_since(0, limit=10_000))


def test_an_agent_reads_last_and_changes_nothing(world: World, tmp_path: Path) -> None:
    before = state(world)
    runner = reader(tmp_path, ANSWER)
    jobs = World(world.workspace, world.repo, world.home, tmp_path, runner).jobs
    jobs.start("demo", wish=f"Logins\nare slow: {TOKEN}")
    done = jobs.wait("demo", 60)
    assert (done.state, done.error) == ("succeeded", None) and state(world) == before
    (report,) = last_reports(world.workspace)
    assert [item.kind for item in report.findings] == ["secret", "security", "no_tests"]
    assert report.wish == "Logins are slow: [redacted: GitHub token]"
    ((prompt, policy),) = runner.calls
    assert policy.read_only and policy.worktree == world.worktrees / "demo" / CHECKS_WORKTREE
    assert "Logins are slow" in prompt and AWS not in prompt and TOKEN not in prompt
    registry = RunRegistry("other")
    log = registry.open(world.workspace).run_log
    (attempt,) = log.list_attempts(done.run_id)
    assert attempt.input_tokens == 1_000
    events = str(log.events_since(0, limit=10_000))
    assert "is in the code" not in events
    registry.close()
    world.registry.open(world.workspace)
    everything = kept(world)
    assert AWS not in everything and TOKEN not in everything and "The key" in everything


@pytest.mark.parametrize("case", ["no agent", "fails", "measure only", "unreadable"])
def test_without_an_answer_the_measured_report_is_kept(
    world: World, tmp_path: Path, case: str
) -> None:
    runner: AgentRunner = NotReady(DASHBOARD_PLAN)
    if case == "fails":
        runner = FakeRunner([])
    if case in ("unreadable", "measure only"):
        runner = reader(tmp_path, "no", "no")
    other = World(world.workspace, world.repo, world.home, tmp_path, runner)
    other.jobs.start("demo", measure_only=case == "measure only")
    assert other.jobs.wait("demo", 60).state == "succeeded"
    (report,) = last_reports(world.workspace)
    part = report.part("read")
    state, reason = {
        "no agent": ("not_measured", "No agent is ready to read the code"),
        "fails": ("failed", "unexpected error (RuntimeError)"),
        "measure only": ("not_measured", "only what code measures"),
        "unreadable": ("failed", "couldn't be read"),
    }[case]
    assert part.state == state and reason in (part.reason or "")
    assert [item.kind for item in report.findings] == ["secret", "no_tests"]
    assert len(getattr(runner, "calls", [])) == {"unreadable": 2}.get(case, 0)
    other.registry.close()


def test_cancelled_while_the_agent_reads(world: World, tmp_path: Path) -> None:
    before = state(world)
    runner = FakeRunner(DASHBOARD_PLAN, stall_s=60)
    other = World(world.workspace, world.repo, world.home, tmp_path, runner)
    other.jobs.start("demo")
    other.until("read")
    while not runner.calls:
        time.sleep(0.01)
    assert other.jobs.cancel("demo").state == "cancelled"
    assert last_reports(world.workspace) == [] and state(world) == before
    other.registry.close()


def test_what_refuses_an_audit_before_it_starts(world: World) -> None:
    with pytest.raises(RunLoopError, match="2,000"):
        world.jobs.start("demo", wish="w" * 2_001)
    path = world.workspace / ".spoolhq" / "audit" / "choice.json"
    path.parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")
    with pytest.raises(RunLoopError, match="Repair or delete"):
        world.jobs.start("demo")
    assert path.read_text(encoding="utf-8") == "{" and world.registry.why_held("demo") is None

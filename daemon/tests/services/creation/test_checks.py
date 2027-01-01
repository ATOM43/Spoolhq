"""Opening existing code is never blocked by its commands or its changes (T170)."""

import json
import shlex
import sys
import threading
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.creation import (
    CheckRefused,
    CommandChecks,
    CreateProject,
    CreationError,
    CreationJobs,
    Job,
    StackCommands,
    checks,
)
from spoolhq.services.creation.checks import NO_COPY
from spoolhq.services.git import CHECKS_WORKTREE, GitError
from spoolhq.services.projects import NotConfirmed, load_project, save_project
from spoolhq.services.projects.commands_check import CHECK_FILE, OUTPUT_CHARS, failed_checks
from tests.conftest import commit_file, fake_tool_cmd, run_git
from tests.repo_plan import commit_plan, confirm_now, make_repo_project, ticket_text

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

GATES = ("install", "lint", "test")
PASS = {gate: fake_tool_cmd("pass") for gate in GATES}
BAD = {
    "failed": fake_tool_cmd("fail-test"),
    "timed_out": fake_tool_cmd("sleep"),
    "error": "no-such-program-xyz",
}


@pytest.fixture
def jobs(projects_dir: Path, home: Path) -> CreationJobs:
    return CreationJobs(projects_dir=projects_dir, worktrees_dir=home / "worktrees", home=home)


@pytest.fixture
def checking(projects_dir: Path, home: Path) -> CommandChecks:
    return CommandChecks(projects_dir=projects_dir, worktrees_dir=home / "worktrees")


def open_code(jobs: CreationJobs, repo: Path, commands: dict[str, str], **more: Any) -> Job:
    fields: dict[str, Any] = {"source": "existing", "commands": commands, **more}
    if fields["source"] == "existing":
        fields.setdefault("plan", "machine")
    request = CreateProject(name="demo", repo_path=str(repo), **fields)
    return jobs.wait(jobs.start(request).id, 60)


def no_copy_left(repo: Path, home: Path) -> bool:
    gone = not (home / "worktrees" / "demo" / CHECKS_WORKTREE).exists()
    return gone and run_git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


@pytest.mark.parametrize("gates", [c for n in range(4) for c in combinations(GATES, n)])
def test_any_of_the_commands(
    jobs: CreationJobs, git_repo: Path, projects_dir: Path, gates: tuple[str, ...]
) -> None:
    job = open_code(jobs, git_repo, {gate: PASS[gate] for gate in gates})
    step = job.steps[-1]
    assert (job.state, job.complete, step.name) == ("succeeded", True, "commands")
    assert (step.state, step.passed) == ("passed" if gates else "skipped", list(gates))
    assert step.message is None
    saved = load_project("demo", projects_dir=projects_dir).commands
    assert [gate for gate in GATES if getattr(saved, gate)] == list(gates)


@pytest.mark.parametrize("status", BAD)
@pytest.mark.parametrize("bad", GATES)
def test_a_command_that_does_not_pass_undoes_nothing(
    jobs: CreationJobs,
    git_repo: Path,
    projects_dir: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    bad: str,
    status: str,
) -> None:
    if status == "timed_out":
        monkeypatch.setitem(checks.TIMEOUTS_S, bad, 0.5)  # type: ignore[arg-type]
    job = open_code(jobs, git_repo, {**PASS, bad: BAD[status]})
    step = job.steps[-1]
    assert (job.state, job.rollback, step.state, step.failed) == (
        "succeeded",
        None,
        "skipped",
        [bad],
    )
    # Without an installed copy, lint and test would only fail too.
    assert step.passed == ([] if bad == "install" else [g for g in GATES if g != bad])
    assert step.message and "\n" not in step.message
    commands = load_project("demo", projects_dir=projects_dir).commands
    (entry,) = failed_checks(projects_dir / "demo", commands)
    assert (entry.gate, entry.command, entry.status) == (bad, BAD[status], status)
    assert entry.commit == run_git(git_repo, "rev-parse", "HEAD").strip()
    assert entry.time.endswith("+00:00")
    assert no_copy_left(git_repo, home)


def test_both_failures_are_kept(jobs: CreationJobs, git_repo: Path, projects_dir: Path) -> None:
    job = open_code(jobs, git_repo, {**PASS, "lint": BAD["failed"], "test": BAD["error"]})
    step = job.steps[-1]
    assert (step.passed, step.failed) == (["install"], ["lint", "test"])
    assert step.message == "The lint command failed\nThe test command couldn't start"
    commands = load_project("demo", projects_dir=projects_dir).commands
    assert [e.gate for e in failed_checks(projects_dir / "demo", commands)] == ["lint", "test"]


def conflict(repo: Path) -> None:
    run_git(repo, "checkout", "--quiet", "-b", "other")
    commit_file(repo, "app.py", "theirs\n", "theirs")
    run_git(repo, "checkout", "--quiet", "main")
    commit_file(repo, "app.py", "ours\n", "ours")
    with pytest.raises(Exception, match="merge"):
        run_git(repo, "merge", "--quiet", "other")


def dirty(repo: Path, how: str) -> None:
    commit_file(repo, "app.py", "x = 1\n", "code")
    if how == "conflicted":
        return conflict(repo)
    (repo / ("new.py" if how == "untracked" else "app.py")).write_bytes(b"broken(\n")
    if how == "staged":
        run_git(repo, "add", "app.py")


def state(repo: Path) -> tuple[str, str, bytes]:
    status = run_git(repo, "status", "--porcelain=v2", "--branch", "--ignored")
    return status, run_git(repo, "stash", "list"), (repo / "app.py").read_bytes()


@pytest.mark.parametrize("how", ["changed", "staged", "untracked", "conflicted"])
def test_uncommitted_changes_are_left_alone(
    jobs: CreationJobs, git_repo: Path, projects_dir: Path, how: str
) -> None:
    dirty(git_repo, how)
    before = state(git_repo)
    # Passes on the commit only: the checkout's files aren't what is checked.
    test = fake_tool_cmd("append", "app.py")
    job = open_code(jobs, git_repo, {"test": test}, plan="repository")
    assert [(s.name, s.state) for s in job.steps] == [
        ("workspace", "passed"),
        ("plan", "skipped"),
        ("commands", "passed"),
    ]
    why = "merge is in progress" if how == "conflicted" else "uncommitted changes"
    assert why in (job.steps[1].message or "")
    assert state(git_repo) == before
    assert load_project("demo", projects_dir=projects_dir).commands.test == test


@pytest.mark.parametrize("how", ["changed", "staged", "untracked", "conflicted"])
def test_a_repository_with_a_plan_opens_with_changes(
    jobs: CreationJobs, git_repo: Path, how: str
) -> None:
    commit_plan(git_repo, {"project.yaml": "{}\n", "tickets/T01-greet.md": ticket_text("T01")})
    dirty(git_repo, how)
    before = state(git_repo)
    job = open_code(jobs, git_repo, {}, source="plan")
    assert (job.state, [s.name for s in job.steps]) == ("succeeded", ["open"])
    assert state(git_repo) == before


def test_no_copy_undoes_nothing(
    jobs: CreationJobs, git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object) -> None:
        raise GitError("disk full")

    monkeypatch.setattr(checks, "detached_worktree", refuse)
    job = open_code(jobs, git_repo, PASS)
    assert (job.state, job.steps[-1].state) == ("succeeded", "skipped")
    assert job.steps[-1].message == f"{NO_COPY}: disk full"


def test_the_output_is_kept_short_and_plain(
    checking: CommandChecks, jobs: CreationJobs, git_repo: Path, projects_dir: Path, tmp_path: Path
) -> None:
    open_code(jobs, git_repo, {})
    python = Path(sys.executable).as_posix()
    noise = "<script>alert(1)</script>\x1b[31m\x07\x9b" + "x" * 3_000
    script = tmp_path / "noisy.py"
    script.write_text(f"raise SystemExit({noise!r} * 20)", encoding="utf-8")
    checking.start("demo", StackCommands(test=shlex.join([python, script.as_posix()])))
    done = wait(checking)
    assert [r.status.value for r in done.results] == ["failed"]
    (entry,) = json.loads((projects_dir / "demo" / CHECK_FILE).read_text(encoding="utf-8"))
    assert 0 < len(entry["output"]) <= OUTPUT_CHARS
    for text in (entry["output"], done.results[0].output):
        assert not {"\x1b", "\x07", "\x9b"} & set(text)


def wait(checking: CommandChecks) -> checks.Check:
    checking._checks["demo"][2].join(60)
    check = checking.get("demo")
    assert check is not None
    return check


def test_check_again_forgets_the_failure(
    checking: CommandChecks, jobs: CreationJobs, git_repo: Path, projects_dir: Path, home: Path
) -> None:
    dirty(git_repo, "changed")
    open_code(jobs, git_repo, {"test": BAD["failed"]})
    project = load_project("demo", projects_dir=projects_dir)
    before = state(git_repo)
    checking.start("demo")
    assert [(r.gate, r.status.value) for r in wait(checking).results] == [("test", "failed")]
    assert failed_checks(projects_dir / "demo", project.commands)
    project.commands.test = PASS["test"]
    save_project(project, projects_dir=projects_dir)
    checking.start("demo")
    assert wait(checking).state == "done"
    assert not (projects_dir / "demo" / CHECK_FILE).exists()
    assert state(git_repo) == before and no_copy_left(git_repo, home)


def test_what_a_check_refuses(
    checking: CommandChecks, jobs: CreationJobs, git_repo: Path, home: Path, projects_dir: Path
) -> None:
    open_code(jobs, git_repo, {})
    with pytest.raises(CheckRefused, match="no command"):
        checking.start("demo")
    with pytest.raises(CreationError) as refused:
        checking.start("demo", StackCommands(lint="a | b"))
    assert refused.value.field == "commands.lint"
    checking.start("demo", StackCommands(test=BAD["timed_out"]))
    with pytest.raises(CheckRefused, match="being checked already"):
        checking.start("demo", StackCommands(test=PASS["test"]))
    assert checking.running("demo")
    stopped = checking.cancel("demo")
    assert stopped is not None and (stopped.state, stopped.results) == ("stopped", [])
    assert not (projects_dir / "demo" / CHECK_FILE).exists() and no_copy_left(git_repo, home)
    busy = CommandChecks(
        projects_dir=projects_dir, worktrees_dir=home, blocked=lambda project: "a run is going on"
    )
    with pytest.raises(CheckRefused, match="a run is going on"):
        busy.start("demo", StackCommands(test=PASS["test"]))
    assert busy.get("demo") is None


def test_commands_of_a_repository_wait_for_the_confirmation(
    checking: CommandChecks, git_repo: Path, projects_dir: Path, tmp_path: Path
) -> None:
    mark = tmp_path / "mark"
    plan = json.dumps({"commands": {"test": fake_tool_cmd("marker", str(mark))}})
    make_repo_project(git_repo, projects_dir, {"project.yaml": plan})
    for commands in (None, StackCommands(test=PASS["test"])):
        with pytest.raises(NotConfirmed):
            checking.start("demo", commands)
    assert checking.get("demo") is None and not mark.exists()
    confirm_now(projects_dir)
    checking.start("demo")
    assert wait(checking).state == "done" and mark.exists()


def test_a_stop_before_the_project_is_complete_undoes_it(
    jobs: CreationJobs, git_repo: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spoolhq.services.creation import job as job_module

    real, started, go = job_module.init_project, threading.Event(), threading.Event()

    def slow(*args: Any, **kwargs: Any) -> Any:
        made = real(*args, **kwargs)
        started.set()
        assert go.wait(30)
        return made

    monkeypatch.setattr(job_module, "init_project", slow)
    request = CreateProject(
        name="demo",
        source="existing",
        repo_path=str(git_repo),
        plan="machine",
        commands=StackCommands(**PASS),
    )
    job_id = jobs.start(request).id
    assert started.wait(30)
    assert not jobs.get(job_id).complete
    jobs._jobs[job_id][1].set()
    go.set()
    job = jobs.wait(job_id, 30)
    assert (job.state, job.complete) == ("cancelled", False)
    assert not (projects_dir / "demo").exists()

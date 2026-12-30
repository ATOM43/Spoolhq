"""A worktree whose ``.git`` the agent changed ends the attempt before any git command
there, and a run without a known git folder starts no agent (T132)."""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.git import GitError, runner
from spoolhq.services.runloop import gitlink
from spoolhq.services.runs import AttemptStatus, RunRegistry, RunStatus
from tests.conftest import patch_module, run_git, write_git_file
from tests.services.runloop.conftest import (
    Hooked,
    LoopFactory,
    Transcripts,
)
from tests.services.runloop.test_repo_safety import run_once
from tests.services.runloop.test_unattended import status

pytestmark = pytest.mark.integration


class GitCalls:
    """The git commands started inside ``watch``, once it is set. All of SpoolHQ's git goes
    through ``services/git/runner.py`` (a test asserts it)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.watch: Path | None = None
        self.seen: list[Any] = []

        def recording(args: Any, **kwargs: Any) -> Any:
            if self.watch is not None and Path(kwargs["cwd"]).resolve().is_relative_to(self.watch):
                self.seen.append(args)
            return subprocess.run(args, **kwargs)  # noqa: S603 - what the runner built

        patch_module(monkeypatch, runner, "subprocess", run=recording)


@pytest.fixture
def git_calls(monkeypatch: pytest.MonkeyPatch) -> GitCalls:
    return GitCalls(monkeypatch)


def remove(worktree: Path) -> None:
    (worktree / ".git").unlink()


def own_repository(worktree: Path) -> None:
    remove(worktree)
    run_git(worktree, "init", "--quiet", "-b", "main")


def symlink(worktree: Path) -> None:
    target = worktree.parent / "elsewhere"
    (worktree / ".git").rename(target)  # the same content, through a link
    (worktree / ".git").symlink_to(target)


def other_repository(worktree: Path) -> None:
    evil = worktree / "evil"
    evil.mkdir()
    run_git(evil, "init", "--quiet", "-b", "main")
    write_git_file(worktree, f"gitdir: {evil / '.git'}\n".encode())


def not_utf8(worktree: Path) -> None:
    write_git_file(worktree, b"gitdir: \xff\n")


def tampering(
    change: Callable[[Path], None], calls: GitCalls, transcripts: Transcripts
) -> tuple[Hooked, FakeRunner]:
    def before(policy: AgentPolicy) -> None:
        if calls.watch is None:
            change(policy.worktree)
            calls.watch = policy.worktree.resolve()

    fake = FakeRunner([transcripts.implement()] * 2)
    return Hooked(fake, before), fake


@pytest.mark.parametrize("change", [remove, own_repository, symlink, other_repository])
def test_a_changed_git_file_ends_the_attempt_and_no_git_runs_there(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
    worktrees: Path,
    git_calls: GitCalls,
    request: pytest.FixtureRequest,
    change: Callable[[Path], None],
) -> None:
    if change is symlink:
        request.getfixturevalue("symlinks")
    main = run_git(repo, "rev-parse", "main")
    agent, fake = tampering(change, git_calls, transcripts)
    loop, gates = make_loop(agent, FakeRunner([]))

    run = run_once(loop)

    log = registry.get("demo").run_log
    ended = log.get_run(run.id)
    assert ended.status is RunStatus.BLOCKED
    assert ended.reason is not None
    assert ended.reason.startswith("The worktree's .git was changed: ")
    assert "discard the ticket to start again" in ended.reason
    [attempt] = log.list_attempts(run.id)
    assert (attempt.status, attempt.failure) == (AttemptStatus.ERROR, None)
    assert len(fake.calls) == 1 and gates.calls == []
    assert git_calls.seen == []
    # Discarding needs no git in the folder either, and leaves main alone.
    loop.discard("demo", "T01")
    assert git_calls.seen == []
    assert not (worktrees / "demo" / "T01").exists()
    assert run_git(repo, "rev-parse", "main") == main
    assert status(projects_dir, "T01") == "ready"


def test_a_cancel_after_the_change_still_cancels(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    worktrees: Path,
    git_calls: GitCalls,
) -> None:
    agent, _ = tampering(remove, git_calls, transcripts)
    loop, _ = make_loop(agent, FakeRunner([]))
    change = agent.before

    def cancelled(policy: AgentPolicy) -> None:
        change(policy)
        loop.cancel("demo")

    agent.before = cancelled
    run = run_once(loop)
    assert registry.get("demo").run_log.get_run(run.id).status is RunStatus.CANCELLED
    assert git_calls.seen == []
    assert not (worktrees / "demo" / "T01").exists()


@pytest.mark.parametrize("change", [other_repository, not_utf8])
def test_a_run_goes_on_only_in_a_folder_whose_link_is_whole(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    worktrees: Path,
    git_calls: GitCalls,
    change: Callable[[Path], None],
) -> None:
    # A paused run whose folder changed since the last check, as after a crash.
    loop, _ = make_loop(
        [transcripts.implement(outcome="usage_limit"), transcripts.implement()], FakeRunner([])
    )
    run = run_once(loop)
    log = registry.get("demo").run_log
    assert log.get_run(run.id).status is RunStatus.PAUSED
    folder = worktrees / "demo" / "T01"
    change(folder)
    git_calls.watch = folder.resolve()
    loop.resume("demo")
    loop.wait("demo")
    ended = log.get_run(run.id)
    assert ended.status is RunStatus.BLOCKED
    assert "The worktree's .git was changed" in (ended.reason or "")
    assert git_calls.seen == []


def test_an_unknown_git_folder_starts_no_agent(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(repo: Path) -> Path:
        raise GitError(f"cannot find the git folder of {repo}")

    monkeypatch.setattr(gitlink, "git_folder", missing)
    fake = FakeRunner([transcripts.implement()])
    loop, _ = make_loop(fake, FakeRunner([]))
    run = run_once(loop)
    ended = registry.get("demo").run_log.get_run(run.id)
    assert ended.status is RunStatus.PAUSED
    assert ended.reason is not None
    assert ended.reason.startswith("SpoolHQ can't start its agents safely: cannot find the git")
    assert "kept read-only for the agent" in ended.reason
    assert fake.calls == []


def test_the_policy_names_the_repositorys_own_git_folder(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    repo: Path,
    worktrees: Path,
    git_calls: GitCalls,
) -> None:
    agent, fake = tampering(lambda _: None, git_calls, transcripts)
    loop, _ = make_loop(agent, [transcripts.review("approve")])
    run_once(loop)
    [(_, policy)] = fake.calls
    link = (worktrees / "demo" / "T01").resolve() / ".git"
    assert policy.git_paths == ((repo / ".git").resolve(), link)
    assert git_calls.seen  # an untouched worktree gets its commit: the recorder sees git

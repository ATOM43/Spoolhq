"""Finished attempts of a cancelled or discarded ticket stay in git (T131)."""

from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.git import GitError, WorktreeManager, kept_refs
from spoolhq.services.runloop import (
    Agents,
    LocalIntegrator,
    RunLoop,
    RunLoopError,
    describe_history,
    ticket_history,
)
from spoolhq.services.runs import RunStatus
from tests.conftest import run_git
from tests.services.runloop.conftest import FakeGates, Hooked, LoopFactory, Transcripts, failing
from tests.services.runloop.test_queue import log_of, status

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]
REF = "refs/spoolhq/kept/T01/"


@pytest.fixture
def loop(make_loop: LoopFactory) -> RunLoop:
    return make_loop([], gates=[failing(f"t::{n}") for n in range(40)])[0]


def cancel_after(loop: RunLoop, transcripts: Transcripts, attempts: int) -> int:
    """Run T01 and cancel it while the agent writes in the attempt after ``attempts``."""
    calls: list[AgentPolicy] = []

    def hook(policy: AgentPolicy) -> None:
        calls.append(policy)
        if len(calls) > attempts:
            (policy.worktree / "unfinished.py").write_text("x = 0\n", encoding="utf-8")
            loop.cancel("demo")

    scripts = [transcripts.implement({"hello.py": f"x = {n}\n"}) for n in range(attempts + 1)]
    loop.agents = Agents(Hooked(FakeRunner(scripts), hook), FakeRunner([]))
    run = loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    assert log_of(loop).get_run(run.id).status is RunStatus.CANCELLED
    return run.id


def branches(repo: Path) -> str:
    return run_git(repo, "branch", "--format=%(refname:short)").strip()


def test_a_cancel_after_two_attempts_keeps_the_second_ones_commit(
    loop: RunLoop, transcripts: Transcripts, repo: Path, tmp_path: Path
) -> None:
    run_id = cancel_after(loop, transcripts, 2)

    assert list(kept_refs(repo)) == [f"{REF}{run_id}"]
    shown = run_git(repo, "log", "-1", "--format=%s", f"{REF}{run_id}")
    assert shown.startswith("spool: T01 attempt 2")
    files = run_git(repo, "ls-tree", "--name-only", f"{REF}{run_id}").split()
    assert "hello.py" in files and "unfinished.py" not in files  # only what was committed
    assert (branches(repo), status(loop, "T01")) == ("main", ["ready"])

    [work] = loop.kept("demo")
    assert (work.ticket_id, work.run_id, work.commits, work.how) == ("T01", run_id, 2, "cancelled")
    [entry] = [e for e in ticket_history(log_of(loop), "T01").entries if e.kind == "cancelled"]
    assert entry.title == "Cancelled · 2 commits kept"
    [text] = entry.texts
    assert text.text == f"git switch -c <name> {REF}{run_id}"
    assert describe_history(ticket_history(log_of(loop), "T01"))[-1].endswith(text.text)

    bare = tmp_path / "remote.git"
    run_git(tmp_path, "init", "--quiet", "--bare", str(bare))
    run_git(repo, "push", "--quiet", "--all", str(bare))
    assert run_git(bare, "for-each-ref", "--format=%(refname)").split() == ["refs/heads/main"]

    run_git(repo, "switch", "--quiet", "-c", "again", work.ref)
    assert (repo / "hello.py").read_text(encoding="utf-8") == "x = 1\n"


def test_without_commits_there_is_no_ref(
    loop: RunLoop, transcripts: Transcripts, repo: Path
) -> None:
    cancel_after(loop, transcripts, 0)
    assert kept_refs(repo) == {} and loop.kept("demo") == []
    assert all(e.kind != "cancelled" for e in ticket_history(log_of(loop), "T01").entries)


def test_a_paused_run_and_a_discard_keep_them_too(
    loop: RunLoop, transcripts: Transcripts, repo: Path
) -> None:
    def start(second: str) -> int:
        scripts = [transcripts.implement(), transcripts.implement(outcome=second)]
        loop.agents = Agents(FakeRunner(scripts), FakeRunner([]))
        run = loop.start("demo", ticket_id="T01")
        loop.wait("demo", 60)
        return run.id

    paused = start("usage_limit")
    loop.cancel("demo")
    blocked = start("error")
    loop.discard("demo", "T01")
    assert sorted(kept_refs(repo)) == [f"{REF}{paused}", f"{REF}{blocked}"]
    assert [work.how for work in loop.kept("demo")] == ["discarded", "cancelled"]
    assert branches(repo) == "main"


def test_the_sixth_removes_the_oldest_and_a_merge_removes_all(
    loop: RunLoop, transcripts: Transcripts, repo: Path
) -> None:
    ids = [cancel_after(loop, transcripts, 1) for _ in range(6)]
    assert sorted(kept_refs(repo)) == sorted(f"{REF}{run_id}" for run_id in ids[1:])
    first = next(e for e in ticket_history(log_of(loop), "T01").entries if e.kind == "cancelled")
    assert (first.title, first.texts) == ("Cancelled · 1 commit, no longer kept", ())

    # Another project's, on the same repository, is not this one's to remove.
    run_git(repo, "update-ref", "refs/spoolhq/kept/T01/99", "main")
    loop.gates = FakeGates()
    loop.integrator = LocalIntegrator()
    loop.agents = Agents(
        FakeRunner([transcripts.implement()]), FakeRunner([transcripts.review("approve")])
    )
    loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    assert status(loop, "T01") == ["done"]
    assert list(kept_refs(repo)) == ["refs/spoolhq/kept/T01/99"]
    assert loop.kept("demo") == []


def test_a_ref_that_another_project_has_is_not_overwritten(
    loop: RunLoop, transcripts: Transcripts, repo: Path
) -> None:
    run_git(repo, "update-ref", f"{REF}1", "main")
    assert cancel_after(loop, transcripts, 1) == 1
    [work] = loop.kept("demo")
    assert work.ref == f"{REF}1-2"
    assert kept_refs(repo)[f"{REF}1"] == run_git(repo, "rev-parse", "main").strip()


def test_a_cancel_that_failed_halfway_is_recorded_once(
    loop: RunLoop, transcripts: Transcripts, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripts = [transcripts.implement(), transcripts.implement(outcome="usage_limit")]
    loop.agents = Agents(FakeRunner(scripts), FakeRunner([]))
    loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)

    def broken(*_args: object, **_kwargs: object) -> None:
        raise GitError("busy")

    with monkeypatch.context() as patch:
        patch.setattr(WorktreeManager, "teardown", broken)
        with pytest.raises(RunLoopError):
            loop.cancel("demo")
    loop.cancel("demo")
    assert len(loop.kept("demo")) == 1
    kinds = [entry.kind for entry in ticket_history(log_of(loop), "T01").entries]
    assert kinds.count("cancelled") == 1

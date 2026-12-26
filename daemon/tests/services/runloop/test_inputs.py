"""A ticket whose files aren't in the repository never starts (T131)."""

from pathlib import Path

import pytest

from spoolhq.services.runloop import CannotUnblockError, RunLoop, RunLoopError, unblock_several
from spoolhq.services.runs import AttemptKind, RunLog, RunStatus, queued_unblocks
from tests.conftest import commit_file
from tests.services.runloop.conftest import LoopFactory, Transcripts, write_ticket
from tests.services.runloop.test_queue import NOTE, limits, log_of, merged, status, working

pytestmark = pytest.mark.integration
WHY = (
    "files it reads aren't ready: data/runs.csv (missing). Add the file and commit it, then"
    " unblock the ticket"
)


@pytest.fixture
def loop(make_loop: LoopFactory, project: Path) -> RunLoop:
    """T01 reads a file that isn't there; T03 depends on it."""
    path = next((project / "tickets").glob("T01-*.md"))
    text = path.read_text(encoding="utf-8")
    text = text.replace("estimate_h: 1\n", "estimate_h: 1\ninputs: [data/runs.csv]\n", 1)
    path.write_text(text, encoding="utf-8", newline="\n")
    write_ticket(project, "T03", deps=["T01"])
    return make_loop([])[0]


def nothing_was_started(loop: RunLoop, log: RunLog, worktrees: Path) -> None:
    [run] = log.list_runs(ticket_id="T01")
    assert (run.status, run.reason) == (RunStatus.BLOCKED, WHY)
    assert log.list_attempts(run.id) == []
    assert not list(worktrees.glob("**/T01*"))
    assert log.run_usage(run.id).weighted_tokens == 0
    assert status(loop, "T01") == ["blocked"]


def test_it_is_blocked_with_the_path_and_starts_after_the_commit(
    loop: RunLoop, transcripts: Transcripts, repo: Path, worktrees: Path
) -> None:
    with pytest.raises(RunLoopError, match=r"T01 is blocked: files .* data/runs\.csv \(missing\)"):
        loop.start("demo", ticket_id="T01")
    nothing_was_started(loop, log_of(loop), worktrees)
    assert not loop.active("demo")

    with pytest.raises(RunLoopError, match=r"T01 stays blocked: .*data/runs\.csv"):
        loop.unblock("demo", "T01", NOTE)
    nothing_was_started(loop, log_of(loop), worktrees)

    commit_file(repo, "data/runs.csv", "1\n", "data")
    loop.agents = working(transcripts, ".")
    run = loop.unblock("demo", "T01", NOTE)
    loop.wait("demo")
    assert merged(loop) == ["T01"]
    assert [a.kind for a in log_of(loop).list_attempts(run.id)] == [AttemptKind.INITIAL]
    [(prompt, _)] = loop.agents.implementer.calls  # type: ignore[attr-defined]
    assert NOTE in prompt
    assert "They are in the repository already" in prompt and "- `data/runs.csv`" in prompt


def test_an_unattended_run_all_goes_on_with_the_others(
    loop: RunLoop, transcripts: Transcripts, projects_dir: Path, worktrees: Path
) -> None:
    limits(projects_dir, unattended=True)
    loop.agents = working(transcripts, ".")
    assert loop.start("demo", "all").ticket_id == "T02"
    loop.wait("demo")
    assert merged(loop) == ["T02"]
    nothing_was_started(loop, log_of(loop), worktrees)
    assert status(loop, "T01", "T02", "T03") == ["blocked", "done", "ready"]


@pytest.mark.parametrize("unattended", [True, False])
def test_the_same_when_it_comes_later(
    loop: RunLoop,
    transcripts: Transcripts,
    projects_dir: Path,
    project: Path,
    worktrees: Path,
    unattended: bool,
) -> None:
    write_ticket(project, "T00")
    limits(projects_dir, unattended=unattended)
    loop.agents = working(transcripts, "..")
    loop.start("demo", "all")
    loop.wait("demo")
    assert merged(loop) == (["T00", "T02"] if unattended else ["T00"])
    nothing_was_started(loop, log_of(loop), worktrees)


def test_the_unblock_queue_checks_again_too(
    loop: RunLoop, transcripts: Transcripts, repo: Path
) -> None:
    with pytest.raises(RunLoopError):
        loop.start("demo", ticket_id="T01")
    with pytest.raises(CannotUnblockError, match=r"T01 stays blocked: .*data/runs\.csv"):
        unblock_several(loop, "demo", ["T01"], NOTE)
    commit_file(repo, "data/runs.csv", "1\n", "data")
    loop.agents = working(transcripts, "...")
    unblock_several(loop, "demo", ["T01"], NOTE)
    loop.wait("demo")
    assert merged(loop) == ["T01", "T02", "T03"]
    assert queued_unblocks(log_of(loop)) == {}


def test_discard_makes_it_ready_again(loop: RunLoop) -> None:
    with pytest.raises(RunLoopError):
        loop.start("demo", ticket_id="T01")
    loop.discard("demo", "T01")
    assert status(loop, "T01") == ["ready"]

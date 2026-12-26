"""An internal error: SpoolHQ is broken, not the ticket (T131)."""

from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.runloop import Agents, RunLoop
from spoolhq.services.runloop.crash import FAULT
from spoolhq.services.runs import AttemptStatus, EventKind, RunLog, RunStatus
from tests.services.runloop.conftest import Hooked, LoopFactory, Transcripts
from tests.services.runloop.test_loop import lock_is_free
from tests.services.runloop.test_queue import NOTE, limits, log_of, merged, status, working

pytestmark = pytest.mark.integration


def breaking(transcripts: Transcripts, *errors: str) -> Agents:
    """An implementer whose runs fail inside SpoolHQ with each of ``errors``, then work."""
    left = list(errors)

    def boom(_policy: AgentPolicy) -> None:
        if left:
            raise RuntimeError(left.pop(0))

    scripts = [transcripts.implement() for _ in range(len(errors) + 3)]
    return Agents(
        Hooked(FakeRunner(scripts), boom), FakeRunner([transcripts.review("approve")] * 3)
    )


def attempts(log: RunLog, run_id: int) -> list[AttemptStatus]:
    return [attempt.status for attempt in log.list_attempts(run_id)]


@pytest.mark.parametrize("unattended", [True, False])
def test_it_pauses_the_run_and_resume_goes_on(
    make_loop: LoopFactory, transcripts: Transcripts, projects_dir: Path, unattended: bool
) -> None:
    limits(projects_dir, unattended=unattended)
    loop, _ = make_loop([])
    loop.agents = breaking(transcripts, "boom")
    run = loop.start("demo", "all")
    loop.wait("demo", 60)

    log = log_of(loop)
    paused = log.get_run(run.id)
    assert paused.status is RunStatus.PAUSED and paused.reset_at is None
    assert paused.reason == (
        f"internal error: boom. {FAULT}. Update or fix SpoolHQ, then resume the run"
    )
    [attempt] = log.list_attempts(run.id)
    assert (attempt.status, attempt.failure) == (AttemptStatus.INTERRUPTED, None)
    assert status(loop, "T01", "T02") == ["running", "ready"]  # no other ticket started
    assert not [e for e in log.events_since(0) if e.kind is EventKind.RESOLUTION]

    loop.resume("demo")
    loop.wait("demo", 60)
    assert attempts(log, run.id) == [AttemptStatus.INTERRUPTED, AttemptStatus.APPROVED]
    assert "T01" in merged(loop)


def crash_twice(loop: RunLoop, second: str) -> RunStatus:
    run = loop.start("demo", "all")
    loop.wait("demo", 60)
    assert log_of(loop).get_run(run.id).status is RunStatus.PAUSED
    assert second
    loop.resume("demo")
    loop.wait("demo", 60)
    assert attempts(log_of(loop), run.id) == [AttemptStatus.INTERRUPTED] * 2
    return log_of(loop).get_run(run.id).status


def test_the_same_one_twice_in_a_row_blocks_the_ticket(
    make_loop: LoopFactory, transcripts: Transcripts, projects_dir: Path, project: Path
) -> None:
    limits(projects_dir, unattended=True)
    loop, _ = make_loop([])
    loop.agents = breaking(transcripts, "boom", "boom")
    assert crash_twice(loop, "boom") is RunStatus.BLOCKED
    [run] = log_of(loop).list_runs()  # and no other ticket started
    assert run.reason is not None and "twice in a row" in run.reason
    assert status(loop, "T01", "T02") == ["blocked", "ready"]
    assert lock_is_free(project) and not loop.active("demo")

    loop.agents = working(transcripts, ".")
    loop.unblock("demo", "T01", NOTE)
    loop.wait("demo", 60)
    assert merged(loop) == ["T01"]


def test_another_one_pauses_again(make_loop: LoopFactory, transcripts: Transcripts) -> None:
    loop, _ = make_loop([])
    loop.agents = breaking(transcripts, "boom", "boom boom")
    assert crash_twice(loop, "boom boom") is RunStatus.PAUSED


def test_an_error_after_a_cancel_is_a_cancel(
    make_loop: LoopFactory, transcripts: Transcripts
) -> None:
    loop, _ = make_loop([])

    def boom(_policy: AgentPolicy) -> None:
        loop.cancel("demo")
        raise RuntimeError("boom")

    loop.agents = Agents(Hooked(FakeRunner([transcripts.implement()]), boom), FakeRunner([]))
    run = loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    assert log_of(loop).get_run(run.id).status is RunStatus.CANCELLED
    assert status(loop, "T01") == ["ready"]

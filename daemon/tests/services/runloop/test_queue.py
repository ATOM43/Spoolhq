"""Unblocking several tickets at once (T130): the queue, its order, what follows it, and what
takes a ticket out of it."""

from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import (
    Agents,
    CannotUnblockError,
    NotFoundError,
    RunActiveError,
    RunLoop,
    RunLoopError,
    leave,
    unblock_several,
)
from spoolhq.services.runs import AttemptKind, RunLog, RunRegistry, RunStatus, queued_unblocks
from spoolhq.services.tickets import load_ticket
from tests.services.runloop.conftest import Hooked, LoopFactory, Transcripts, write_ticket
from tests.services.runloop.test_restore import Start, start_daemon

__all__ = ["start_daemon"]
pytestmark = pytest.mark.integration
NOTE = "the package registry works again"
IDS = ("T01", "T02", "T03")


def log_of(loop: RunLoop) -> RunLog:
    return loop._registry.get("demo").run_log


def status(loop: RunLoop, *ids: str) -> list[str]:
    return [load_ticket("demo", t, projects_dir=loop.projects_dir).meta.status for t in ids]


def runs(loop: RunLoop, ticket_id: str) -> list[AttemptKind]:
    [run] = log_of(loop).list_runs(ticket_id=ticket_id)
    return [a.kind for a in log_of(loop).list_attempts(run.id)]


def limits(projects_dir: Path, unattended: bool = False, tokens: int | None = None) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.run.unattended = unattended
    if tokens is not None:
        settings.run.budget_tokens = tokens
    save_project(settings, projects_dir=projects_dir)


def block(loop: RunLoop, transcripts: Transcripts, *ids: str) -> None:
    """Block each ticket with an agent error."""
    kept = loop.agents
    for ticket_id in ids:
        loop.agents = Agents(FakeRunner([transcripts.implement(outcome="error")]), FakeRunner([]))
        loop.start("demo", ticket_id=ticket_id)
        loop.wait("demo")
    assert status(loop, *ids) == ["blocked"] * len(ids)
    loop.agents = kept


def working(
    transcripts: Transcripts, outcomes: str, before: Callable[[AgentPolicy], None] | None = None
) -> Agents:
    """One implementer run per letter: ``.`` works, ``x`` fails, ``l`` hits a usage limit."""
    kinds = {".": "success", "x": "error", "l": "usage_limit"}
    work = FakeRunner([transcripts.implement(outcome=kinds[o]) for o in outcomes])
    review = FakeRunner([transcripts.review("approve") for o in outcomes if o == "."])
    return Agents(Hooked(work, before) if before else work, review)


def merged(loop: RunLoop) -> list[str]:
    return loop.integrator.calls  # type: ignore[union-attr, attr-defined, no-any-return]


@pytest.fixture
def loop(make_loop: LoopFactory) -> RunLoop:
    return make_loop([])[0]


def test_run_all_follows_the_queue_in_plan_order(
    loop: RunLoop, transcripts: Transcripts, project: Path
) -> None:
    block(loop, transcripts, *IDS)
    write_ticket(project, "T00")  # lower than all of them, but queued tickets go first
    loop.agents = working(transcripts, "....")
    run = unblock_several(loop, "demo", ["T03", "T01", "T02", "T01"], NOTE)
    assert run.ticket_id == "T01"
    loop.wait("demo")
    assert merged(loop) == [*IDS, "T00"]
    for ticket_id in IDS:
        assert runs(loop, ticket_id)[-1] is AttemptKind.PR_CHANGES
    prompts = [call[0] for call in loop.agents.implementer.calls]  # type: ignore[attr-defined]
    assert [NOTE in prompt for prompt in prompts] == [True, True, True, False]
    assert queued_unblocks(log_of(loop)) == {}
    assert loop.current("demo").mode == "all"


def test_stop_ends_with_the_queue(loop: RunLoop, transcripts: Transcripts) -> None:
    block(loop, transcripts, "T01", "T03")
    loop.agents = working(transcripts, "..")
    unblock_several(loop, "demo", ["T03", "T01"], NOTE, then="stop")
    loop.wait("demo")
    assert merged(loop) == ["T01", "T03"]
    assert status(loop, "T02") == ["ready"]
    assert loop.current("demo").mode == "queue"


def test_one_that_is_not_blocked_changes_nothing(loop: RunLoop, transcripts: Transcripts) -> None:
    block(loop, transcripts, "T01", "T02")
    events = len(log_of(loop).events_since(0, limit=10_000))
    with pytest.raises(CannotUnblockError) as refused:
        unblock_several(loop, "demo", ["T01", "T03", "T02", "T09"], NOTE)
    assert refused.value.code == "not_blocked"
    assert refused.value.problems == {
        "T03": "T03 is ready, not blocked",
        "T09": "T09 not found in 'demo'",
    }
    assert status(loop, *IDS) == ["blocked", "blocked", "ready"]
    assert queued_unblocks(log_of(loop)) == {} and not loop.active("demo")
    assert len(log_of(loop).events_since(0, limit=10_000)) == events
    with pytest.raises(RunLoopError, match="say what should change"):
        unblock_several(loop, "demo", ["T01"], "  ")
    with pytest.raises(RunLoopError, match="too long"):
        unblock_several(loop, "demo", ["T01"], "x" * 70_000)
    assert queued_unblocks(log_of(loop)) == {} and not loop.active("demo")


def test_a_gone_worktree_is_named(
    loop: RunLoop, transcripts: Transcripts, projects_dir: Path
) -> None:
    block(loop, transcripts, "T01", "T02")
    loop._manager(load_project("demo", projects_dir=projects_dir)).teardown("T02")
    with pytest.raises(CannotUnblockError, match="the worktree of T02 is gone"):
        unblock_several(loop, "demo", ["T01", "T02"], NOTE)


def test_queued_during_run_all_goes_before_the_next_ready_ticket(
    loop: RunLoop, transcripts: Transcripts
) -> None:
    block(loop, transcripts, "T03")
    asked: list[int] = []

    def before(_policy: AgentPolicy) -> None:
        if not asked:
            asked.append(unblock_several(loop, "demo", ["T03"], NOTE, then="stop").id)
            assert "T03" in queued_unblocks(log_of(loop))
            assert status(loop, "T03") == ["blocked"]

    loop.agents = working(transcripts, "...", before)
    run = loop.start("demo", "all")
    loop.wait("demo")
    assert asked == [run.id]
    assert merged(loop) == ["T01", "T03", "T02"]


def test_run_all_asked_for_during_a_queue_that_stops(
    loop: RunLoop, transcripts: Transcripts
) -> None:
    block(loop, transcripts, "T02", "T03")

    def before(_policy: AgentPolicy) -> None:
        if status(loop, "T03") == ["blocked"] and not queued_unblocks(log_of(loop)):
            unblock_several(loop, "demo", ["T03"], NOTE, then="run_all")
            assert loop.current("demo").mode == "all"

    loop.agents = working(transcripts, "...", before)
    unblock_several(loop, "demo", ["T02"], NOTE, then="stop")
    loop.wait("demo")
    assert merged(loop) == ["T02", "T03", "T01"]


@pytest.mark.parametrize("ticket_id", [None, "T01"])
def test_a_single_ticket_refuses_it(
    loop: RunLoop, transcripts: Transcripts, ticket_id: str | None
) -> None:
    block(loop, transcripts, "T03")
    seen: list[str | None] = []

    def before(_policy: AgentPolicy) -> None:
        seen.append(loop.current("demo").mode)
        with pytest.raises(RunActiveError):
            unblock_several(loop, "demo", ["T03"], NOTE)

    loop.agents = working(transcripts, ".", before)
    loop.start("demo", "next", ticket_id)
    loop.wait("demo")
    assert seen == ["ticket" if ticket_id else "next"]
    assert queued_unblocks(log_of(loop)) == {}
    assert merged(loop) == ["T01"]


@pytest.mark.parametrize("unattended", [False, True])
def test_one_that_blocks_again_is_never_taken_twice(
    unattended: bool, loop: RunLoop, transcripts: Transcripts, projects_dir: Path
) -> None:
    block(loop, transcripts, *IDS)
    limits(projects_dir, unattended)
    loop.agents = working(transcripts, ".x.")
    unblock_several(loop, "demo", IDS, NOTE)
    loop.wait("demo")
    if unattended:
        assert status(loop, *IDS) == ["done", "blocked", "done"]
        assert queued_unblocks(log_of(loop)) == {}
    else:  # as Run all stops at a block; the third keeps its place
        assert status(loop, *IDS) == ["done", "blocked", "blocked"]
        assert list(queued_unblocks(log_of(loop))) == ["T03"]
    assert len(runs(loop, "T02")) == 2


def test_the_queue_survives_a_restart_and_run_all_takes_it(
    start_daemon: Start, transcripts: Transcripts
) -> None:
    loop = start_daemon()
    block(loop, transcripts, *IDS)
    loop.agents = working(transcripts, "x")
    unblock_several(loop, "demo", IDS, NOTE)
    loop.wait("demo")
    loop = start_daemon()
    assert list(queued_unblocks(log_of(loop))) == ["T02", "T03"]
    loop.agents = working(transcripts, "..")
    loop.start("demo", "all")
    loop.wait("demo")
    assert merged(loop) == ["T02", "T03"]
    assert status(loop, "T01") == ["blocked"]


def test_leaving_the_queue(loop: RunLoop, transcripts: Transcripts) -> None:
    block(loop, transcripts, *IDS)
    loop.agents = working(transcripts, "x")
    unblock_several(loop, "demo", IDS, NOTE)
    loop.wait("demo")
    leave(loop, "demo", "T02")
    assert status(loop, "T02") == ["blocked"]
    with pytest.raises(NotFoundError, match="T02 isn't waiting"):
        leave(loop, "demo", "T02")
    loop.discard("demo", "T03")
    assert queued_unblocks(log_of(loop)) == {}
    assert status(loop, "T03") == ["ready"]


def test_the_single_unblock_takes_it_out_and_stops_after_it(
    loop: RunLoop, transcripts: Transcripts
) -> None:
    block(loop, transcripts, "T01", "T02")
    loop.agents = working(transcripts, "x")
    unblock_several(loop, "demo", ["T01", "T02"], NOTE)
    loop.wait("demo")
    loop.agents = working(transcripts, "x")
    loop.unblock("demo", "T02", "another note")
    loop.wait("demo")
    assert loop.current("demo").mode == "ticket"
    assert status(loop, *IDS) == ["blocked", "blocked", "ready"]
    assert queued_unblocks(log_of(loop)) == {}


def test_a_pause_in_the_middle_of_the_queue_goes_on_after_the_resume(
    loop: RunLoop, transcripts: Transcripts
) -> None:
    block(loop, transcripts, *IDS)
    loop.agents = working(transcripts, ".l..")
    unblock_several(loop, "demo", IDS, NOTE, then="stop")
    loop.wait("demo")
    current = loop.current("demo")
    assert current.run is not None and current.run.status is RunStatus.PAUSED
    assert (current.run.ticket_id, current.mode) == ("T02", "queue")
    loop.resume("demo")
    loop.wait("demo")
    assert merged(loop) == list(IDS)
    assert loop.current("demo").mode == "queue"


def test_a_paused_run_all_goes_on_with_the_plan_after_a_restart(
    start_daemon: Start, transcripts: Transcripts
) -> None:
    loop = start_daemon()
    loop.agents = working(transcripts, "l")
    loop.start("demo", "all")
    loop.wait("demo")
    loop = start_daemon()
    assert loop._active["demo"].mode == "all"
    loop.agents = working(transcripts, "...")
    loop.resume("demo")
    loop.wait("demo")
    assert merged(loop) == list(IDS)


def test_the_token_ceiling_stops_the_queue(
    loop: RunLoop, transcripts: Transcripts, projects_dir: Path, registry: RunRegistry
) -> None:
    block(loop, transcripts, *IDS)
    limits(projects_dir, unattended=True, tokens=1500)
    loop.agents = working(transcripts, "...")
    unblock_several(loop, "demo", IDS, NOTE, then="stop")
    loop.wait("demo")
    current = loop.current("demo")
    assert current.run is not None and current.run.status is RunStatus.PAUSED
    assert len(merged(loop)) < 3
    assert queued_unblocks(log_of(loop)) != {}


def test_nothing_ready_and_nothing_queued(loop: RunLoop, transcripts: Transcripts) -> None:
    block(loop, transcripts, *IDS)
    with pytest.raises(RunLoopError, match="blocked"):
        loop.start("demo", "all")

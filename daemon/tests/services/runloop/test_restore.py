"""A run across a daemon restart: a paused one is taken back, an interrupted one waits."""

from collections.abc import Callable, Iterator, Sequence
from datetime import timedelta
from pathlib import Path

import pytest

from spoolhq.services.projects import init_project
from spoolhq.services.runloop import (
    Agents,
    NotFoundError,
    RunActiveError,
    RunLoop,
    RunLoopError,
    restore_paused,
)
from spoolhq.services.runs import AttemptKind, RunLog, RunRegistry, RunStatus
from spoolhq.services.scheduler import apply_transition
from spoolhq.services.tickets import load_ticket
from tests.services.runloop.conftest import (
    RESET_AT,
    FakeGates,
    FakeRunner,
    ManualClock,
    Merging,
    Transcripts,
    write_ticket,
)

DUE = RESET_AT + timedelta(seconds=60)
Start = Callable[..., RunLoop]


@pytest.fixture
def start_daemon(
    project: Path, projects_dir: Path, worktrees: Path, home: Path, clock: ManualClock
) -> Iterator[Start]:
    """Stops the daemon before, if any, and starts the next one on the same folders."""
    running: list[tuple[RunLoop, RunRegistry]] = []
    count = 0

    def stop() -> None:
        while running:
            loop, registry = running.pop()
            loop.close()
            registry.close()

    def start(implementer: Sequence[Path] = (), reviewer: Sequence[Path] = ()) -> RunLoop:
        nonlocal count
        stop()
        count += 1
        registry = RunRegistry.start(projects_dir, daemon_instance=f"daemon-{count}")
        loop = RunLoop(
            registry,
            projects_dir=projects_dir,
            worktrees_dir=worktrees,
            home=home,
            agents=Agents(FakeRunner(implementer), FakeRunner(reviewer)),
            integrator=Merging(),
            clock=clock,
            gates=FakeGates(),
            poll_s=3600,
        )
        running.append((loop, registry))
        restore_paused(loop)
        return loop

    yield start
    stop()


def log_of(loop: RunLoop) -> RunLog:
    return loop._registry.get("demo").run_log


def status(projects_dir: Path, ticket_id: str = "T01") -> str:
    return load_ticket("demo", ticket_id, projects_dir=projects_dir).meta.status


def pause_on_limit(start_daemon: Start, transcripts: Transcripts, how: str = "usage_limit") -> int:
    loop = start_daemon([transcripts.implement(outcome=how)])
    run = loop.start("demo")
    loop.wait("demo")
    assert log_of(loop).get_run(run.id).status is RunStatus.PAUSED
    return run.id


def finishing(start_daemon: Start, transcripts: Transcripts) -> RunLoop:
    return start_daemon([transcripts.implement()], [transcripts.review("approve")])


def test_a_usage_limit_pause_resumes_by_itself_once_after_a_restart(
    start_daemon: Start, transcripts: Transcripts, clock: ManualClock
) -> None:
    run_id = pause_on_limit(start_daemon, transcripts)
    loop = finishing(start_daemon, transcripts)

    kept = log_of(loop).get_run(run_id)
    assert (kept.status, kept.reason) == (RunStatus.PAUSED, "the implementer hit a usage limit")
    assert kept.reset_at == "2026-10-18T10:00:00.000Z"
    assert kept.daemon_instance == "daemon-2"
    with pytest.raises(RunActiveError):
        loop.start("demo", "next", "T02")
    clock.now = DUE - timedelta(seconds=1)
    assert loop.timer.check() == []
    clock.now = DUE
    assert loop.timer.check() == ["demo"]
    loop.wait("demo")
    assert loop.timer.check() == []
    assert log_of(loop).get_run(run_id).status is RunStatus.DONE
    assert len(log_of(loop).list_attempts(run_id)) == 2


def test_a_reset_that_passed_while_closed_resumes_on_the_first_check(
    start_daemon: Start, transcripts: Transcripts, clock: ManualClock
) -> None:
    run_id = pause_on_limit(start_daemon, transcripts)
    clock.now = DUE + timedelta(hours=9)
    loop = finishing(start_daemon, transcripts)

    assert loop.timer.check() == ["demo"]
    loop.wait("demo")
    assert log_of(loop).get_run(run_id).status is RunStatus.DONE


def test_two_restarts_in_a_row_keep_one_pause_and_one_timer(
    start_daemon: Start, transcripts: Transcripts, clock: ManualClock
) -> None:
    run_id = pause_on_limit(start_daemon, transcripts)
    start_daemon()
    loop = finishing(start_daemon, transcripts)

    assert log_of(loop).get_run(run_id).status is RunStatus.PAUSED
    assert loop.timer.due_at("demo") == DUE
    clock.now = DUE
    assert loop.timer.check() == ["demo"]
    loop.wait("demo")
    assert len(log_of(loop).list_attempts(run_id)) == 2


def test_a_run_paused_by_the_user_waits_for_the_user_after_a_restart(
    start_daemon: Start, transcripts: Transcripts, clock: ManualClock
) -> None:
    loop = start_daemon([transcripts.implement()])
    with loop._mutex:  # the worker can't finish before the pause is asked for
        run = loop.start("demo")
        loop.pause("demo")
    loop.wait("demo")
    loop = finishing(start_daemon, transcripts)

    kept = log_of(loop).get_run(run.id)
    assert (kept.status, kept.reason) == (RunStatus.PAUSED, "paused by the user")
    clock.advance(timedelta(days=30))
    assert loop.timer.check() == []
    with pytest.raises(RunLoopError, match="already paused"):
        loop.pause("demo")
    loop.resume("demo", run.id)
    loop.wait("demo")
    assert log_of(loop).get_run(run.id).status is RunStatus.DONE


def test_the_overload_streak_and_its_limit_carry_on(
    start_daemon: Start, transcripts: Transcripts, clock: ManualClock
) -> None:
    run_id = pause_on_limit(start_daemon, transcripts, "overloaded")
    for resumed in (2, 3, None):
        loop = start_daemon([transcripts.implement(outcome="overloaded")])
        clock.advance(timedelta(hours=1))
        assert loop.timer.check() == ["demo"]
        loop.wait("demo")
        reason = log_of(loop).get_run(run_id).reason or ""
        assert (
            f"automatic resume {resumed} of 3" if resumed else "after 3 automatic resumes"
        ) in reason
    loop = start_daemon()
    clock.advance(timedelta(days=1))
    assert loop.timer.check() == []
    assert log_of(loop).get_run(run_id).status is RunStatus.PAUSED


def test_cancelling_a_paused_run_after_a_restart(
    start_daemon: Start, transcripts: Transcripts, projects_dir: Path, worktrees: Path
) -> None:
    run_id = pause_on_limit(start_daemon, transcripts)
    loop = start_daemon()

    assert loop.cancel("demo", run_id).status is RunStatus.CANCELLED
    assert not (worktrees / "demo" / "T01").exists()
    assert status(projects_dir) == "ready"
    assert loop.timer.due_at("demo") is None
    assert not loop.active("demo")


def test_a_missing_worktree_is_said_at_the_resume(
    start_daemon: Start, transcripts: Transcripts, repo: Path, worktrees: Path
) -> None:
    from spoolhq.services.git import WorktreeManager

    run_id = pause_on_limit(start_daemon, transcripts)
    loop = start_daemon()
    WorktreeManager(repo, "demo", "main", worktrees).teardown("T01")

    with pytest.raises(RunLoopError, match="the worktree of T01 is gone"):
        loop.resume("demo")
    assert log_of(loop).get_run(run_id).status is RunStatus.BLOCKED
    assert loop.timer.due_at("demo") is None
    assert not loop.active("demo")


def left_running(loop: RunLoop, projects_dir: Path, ticket_id: str) -> int:
    """A run the daemon leaves ``running`` when it stops, with its worktree."""
    apply_transition("demo", ticket_id, "running", projects_dir=projects_dir)
    run = log_of(loop).start_run(ticket_id)
    log_of(loop).start_attempt(run.id, AttemptKind.INITIAL)
    settings, _, _ = loop._project("demo")
    loop._manager(settings).create(ticket_id, "Say hello", run.id)
    return run.id


def test_interrupted_runs_wait_and_each_resumes_by_its_id(
    start_daemon: Start, transcripts: Transcripts, projects_dir: Path, clock: ManualClock
) -> None:
    before = start_daemon()
    first = left_running(before, projects_dir, "T01")
    second = left_running(before, projects_dir, "T02")
    loop = start_daemon(
        [transcripts.implement(), transcripts.implement()],
        [transcripts.review("approve"), transcripts.review("approve")],
    )

    log = log_of(loop)
    assert [log.get_run(r).status for r in (first, second)] == [RunStatus.INTERRUPTED] * 2
    clock.advance(timedelta(days=1))
    assert loop.timer.check() == [] and not loop.active("demo")
    with pytest.raises(NotFoundError, match="run 99 is not the run to resume"):
        loop.resume("demo", 99)
    with pytest.raises(RunLoopError) as refused:
        loop.start("demo", "next", "T01")
    assert str(refused.value) == "T01's run was interrupted. Resume it, or discard it"

    loop.resume("demo", first)  # not the newest
    loop.wait("demo")
    assert [log.get_run(r).status for r in (first, second)] == [
        RunStatus.DONE,
        RunStatus.INTERRUPTED,
    ]
    loop.resume("demo", second)
    loop.wait("demo")
    assert log.get_run(second).status is RunStatus.DONE


def test_a_paused_run_is_active_again_once_another_resumed_run_ends(
    start_daemon: Start, transcripts: Transcripts, projects_dir: Path, clock: ManualClock
) -> None:
    before = start_daemon([transcripts.implement(outcome="usage_limit")])
    interrupted = left_running(before, projects_dir, "T02")
    paused = before.start("demo", "next", "T01").id
    before.wait("demo")
    loop = finishing(start_daemon, transcripts)

    loop.resume("demo", interrupted)
    loop.wait("demo")

    assert log_of(loop).get_run(interrupted).status is RunStatus.DONE
    current = loop.current("demo")
    assert current.active and current.run is not None and current.run.id == paused
    assert loop.timer.due_at("demo") == DUE


def test_a_timer_never_resumes_an_interrupted_run(
    start_daemon: Start, transcripts: Transcripts, projects_dir: Path, clock: ManualClock
) -> None:
    before = start_daemon()
    run_id = left_running(before, projects_dir, "T01")
    loop = finishing(start_daemon, transcripts)
    loop.timer.schedule("demo", clock())
    clock.advance(timedelta(hours=1))

    assert loop.timer.check() == ["demo"]
    assert not loop.active("demo")
    assert log_of(loop).get_run(run_id).status is RunStatus.INTERRUPTED


def test_broken_projects_do_not_stop_the_others(
    start_daemon: Start, transcripts: Transcripts, repo: Path, projects_dir: Path
) -> None:
    run_id = pause_on_limit(start_daemon, transcripts)
    for name in ("aaa", "bbb"):  # listed before demo; the first gets a bad project.yaml
        workspace = init_project(name, repo, projects_dir=projects_dir).path
        (workspace / "tickets").mkdir(exist_ok=True)
        write_ticket(workspace, "T01", status="running")
        with RunLog(workspace, daemon_instance="old") as log:
            log.set_run_status(log.start_run("T01").id, RunStatus.PAUSED, "x", reset_at=RESET_AT)
    (projects_dir / "aaa" / "project.yaml").write_text("name: [", encoding="utf-8")

    loop = start_daemon()

    assert loop.active("demo") and loop.timer.due_at("demo") == DUE
    assert log_of(loop).get_run(run_id).status is RunStatus.PAUSED


def test_a_project_that_cannot_be_read_or_is_being_deleted_is_skipped_with_a_log_line(
    start_daemon: Start,
    transcripts: Transcripts,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    pause_on_limit(start_daemon, transcripts)
    loop = start_daemon()

    loop._registry.hold("demo")
    restore_paused(loop)
    assert not loop.active("demo") and "being deleted" in caplog.text
    loop._registry.release("demo")

    def broken(_project: str) -> None:
        raise OSError("no such folder")

    monkeypatch.setattr(loop, "_listing", broken)
    restore_paused(loop)
    assert not loop.active("demo") and "cannot restore the paused run" in caplog.text

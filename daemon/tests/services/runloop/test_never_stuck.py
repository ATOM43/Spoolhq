"""No error in SpoolHQ leaves a run ``running`` without a worker, or a project locked (T175)."""

import sqlite3
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from spoolhq.api.worktrees import keep_for
from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.gates import GateRun
from spoolhq.services.git import GitError, Worktree, WorktreeManager
from spoolhq.services.projects import load_project
from spoolhq.services.runloop import (
    Agents,
    IntegrationResult,
    IntegrationStatus,
    LocalIntegrator,
    RunContext,
    RunLoop,
    RunLoopError,
    finishing,
    inputs,
    integration,
    kept,
    standing,
    unattended,
    unblock_several,
    worker,
)
from spoolhq.services.runloop.model import RunPlace
from spoolhq.services.runs import RunLog, RunRegistry, RunStatus
from tests.conftest import commit_file, run_git
from tests.services.runloop.conftest import (
    PASSING,
    Hooked,
    LoopFactory,
    Transcripts,
    failing,
    write_ticket,
)
from tests.services.runloop.test_loop import lock_is_free
from tests.services.runloop.test_queue import NOTE, limits, log_of, merged, status, working
from tests.services.runloop.test_restore import Start, start_daemon

__all__ = ["start_daemon"]
pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]


def nothing_is_stuck(loop: RunLoop, workspace: Path, since: int = 0) -> None:
    """What holds whenever a worker ended: no run is ``running``, each ticket's status fits its
    last run, and only a paused run keeps the project. ``since``: only later runs count."""
    log, latest = log_of(loop), {}
    for run in [run for run in log.list_runs(limit=1000) if run.id > since]:
        latest.setdefault(run.ticket_id, run)
        assert run.status is not RunStatus.RUNNING, f"run {run.id} of {run.ticket_id}"
    paused = [run for run in latest.values() if run.status is RunStatus.PAUSED]
    for ticket_id, run in latest.items():
        if run.status is not RunStatus.DONE:
            assert run.reason, f"{ticket_id} says no reason"
        fits = {"paused": "running", "cancelled": "ready"}.get(run.status, run.status.value)
        assert status(loop, ticket_id) == [fits]
    assert loop.active("demo") == bool(paused)
    assert lock_is_free(workspace)


def failing_for(
    real: Callable[..., Any], ticket_id: str, error: Exception, times: int = 1
) -> Callable[..., Any]:
    """``real``, except that it raises ``error`` the first ``times`` for ``ticket_id``."""
    left = [error] * times

    def call(self: WorktreeManager, target: Worktree | str, *args: Any, **kwargs: Any) -> Any:
        name = target.ticket_id if isinstance(target, Worktree) else target
        if name == ticket_id and left:
            raise left.pop()
        return real(self, target, *args, **kwargs)

    return call


# --- the six faults of the audit ------------------------------------------------------------


def test_starting_over_gives_back_the_lock_and_the_states(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fault 1: the note of an unblock can't be written."""
    loop = make_loop([])[0]
    with monkeypatch.context() as patch:
        patch.setattr(inputs, "not_ready", lambda *_args: "a file is missing")
        with pytest.raises(Exception, match="a file is missing"):
            loop.start("demo", ticket_id="T01")
    loop.agents = working(transcripts, ".")

    def too_large(*_args: object, **_kwargs: object) -> None:
        raise ValueError("event payload is too large")

    with monkeypatch.context() as patch:
        patch.setattr(inputs, "record_unblock", too_large)
        with pytest.raises(ValueError, match="too large"):
            loop.unblock("demo", "T01", NOTE)
    nothing_is_stuck(loop, project)
    [run] = log_of(loop).list_runs(ticket_id="T01")
    assert (run.status, run.reason) == (RunStatus.BLOCKED, "a file is missing")

    loop.unblock("demo", "T01", NOTE)
    loop.wait("demo", 60)
    assert merged(loop) == ["T01"]


@pytest.mark.parametrize("first", ["T01", "T02"])
def test_an_unexpected_error_while_a_ticket_starts_pauses_the_run(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    first: str,
) -> None:
    """Fault 2, for the first ticket of a run and for a later one."""
    loop = make_loop([])[0]
    loop.agents = working(transcripts, "...")
    broken = failing_for(WorktreeManager.create, first, RuntimeError("boom"))
    monkeypatch.setattr(WorktreeManager, "create", broken)
    loop.start("demo", "all")
    loop.wait("demo", 60)

    nothing_is_stuck(loop, project)
    [run] = log_of(loop).list_runs(ticket_id=first)
    assert run.status is RunStatus.PAUSED
    assert str(run.reason).startswith("internal error: boom. The fault is in SpoolHQ")

    loop.resume("demo")
    loop.wait("demo", 60)
    assert merged(loop) == ["T01", "T02", "T03"]


def test_a_cancel_is_recorded_when_the_worktree_stays(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    worktrees: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fault 3."""
    loop = make_loop([])[0]
    loop.agents = working(transcripts, "..", lambda _policy: loop.cancel("demo") and None)
    locked = failing_for(WorktreeManager.teardown, "T01", PermissionError("in use"))
    monkeypatch.setattr(WorktreeManager, "teardown", locked)
    run = loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)

    nothing_is_stuck(loop, project)
    assert log_of(loop).get_run(run.id).status is RunStatus.CANCELLED
    assert status(loop, "T01") == ["ready"]
    lines = [text for _, text in loop.current("demo").phases]
    assert any(str(worktrees / "demo" / "T01") in line and "in use" in line for line in lines)

    loop.agents = working(transcripts, ".")
    loop.start("demo", ticket_id="T01")  # which removes what is left
    loop.wait("demo", 60)
    assert merged(loop) == ["T01"]


def test_a_summary_that_fails_keeps_nothing(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fault 4."""
    limits(projects_dir, unattended=True)
    loop = make_loop([])[0]
    loop.agents = working(transcripts, "...")

    def too_large(*_args: object) -> None:
        raise ValueError("event payload is too large")

    monkeypatch.setattr(unattended, "record_summary", too_large)
    loop.start("demo", "all")
    loop.wait("demo", 60)
    assert merged(loop) == ["T01", "T02", "T03"]
    nothing_is_stuck(loop, project)


@pytest.mark.parametrize("held", ["T01", "T02"])
def test_an_unattended_run_goes_on_past_a_ticket_that_cannot_start(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    held: str,
) -> None:
    """Fault 5."""
    limits(projects_dir, unattended=True)
    loop = make_loop([])[0]
    loop.agents = working(transcripts, "..")
    broken = failing_for(WorktreeManager.create, held, GitError("no space left"))
    monkeypatch.setattr(WorktreeManager, "create", broken)
    loop.start("demo", "all")
    loop.wait("demo", 60)

    assert merged(loop) == [t for t in ("T01", "T02", "T03") if t != held]
    assert status(loop, held) == ["blocked"]
    nothing_is_stuck(loop, project)


MARKERS = "<<<<<<< ours\nx = 1\n=======\nx = 0\n>>>>>>> theirs\n"


def conflict(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    repo: Path,
    *then: Path,
    gates: Sequence[GateRun] = (PASSING,),
    second: Callable[[AgentPolicy], None] = lambda _policy: None,
) -> RunLoop:
    """T01 conflicts with main after its first attempt; ``then`` are the agent's next answers,
    and ``second`` is done before the first of them."""
    asked: list[int] = []

    def move(policy: AgentPolicy) -> None:
        asked.append(1)
        if len(asked) == 1:
            commit_file(repo, "hello.py", "x = 0\n", "main's hello")
        elif len(asked) == 2:
            second(policy)

    loop = make_loop([], integrator=LocalIntegrator(), gates=gates)[0]
    answers = [transcripts.implement({"hello.py": "x = 1\n"}), *then]
    loop.agents = Agents(
        Hooked(FakeRunner(answers), move), FakeRunner([transcripts.review("approve")] * 3)
    )
    loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    return loop


def test_markers_are_looked_for_after_an_unblock_too(
    make_loop: LoopFactory, transcripts: Transcripts, repo: Path, project: Path
) -> None:
    """Fault 6."""
    left = [transcripts.implement({"hello.py": MARKERS}) for _ in range(2)]
    solved = transcripts.implement({"hello.py": "x = 2\n"})
    loop = conflict(make_loop, transcripts, repo, *left, solved)
    why = "merge conflict with main in: hello.py"
    for _ in range(2):
        [run] = log_of(loop).list_runs(ticket_id="T01")
        assert (run.status, run.reason) == (RunStatus.BLOCKED, why)
        loop.unblock("demo", "T01", NOTE)
        loop.wait("demo", 60)
    assert status(loop, "T01") == ["done"]
    assert run_git(repo, "show", "main:hello.py").strip() == "x = 2"
    nothing_is_stuck(loop, project)


def test_a_conflict_left_by_a_paused_attempt_is_checked_after_the_resume(
    make_loop: LoopFactory, transcripts: Transcripts, repo: Path, project: Path
) -> None:
    """Though the agent ended the merge itself, so that git knows of none any more."""
    limit = transcripts.implement({"other.py": "y = 1\n"}, outcome="usage_limit")
    later = transcripts.implement({"other.py": "y = 2\n"})
    solved = transcripts.implement({"hello.py": "x = 2\n"})

    def commit_markers(policy: AgentPolicy) -> None:
        (policy.worktree / "hello.py").write_bytes(MARKERS.encode())
        run_git(policy.worktree, "add", "--all")
        run_git(policy.worktree, "commit", "--quiet", "--no-verify", "-m", "merged")

    loop = conflict(make_loop, transcripts, repo, limit, later, solved, second=commit_markers)
    [run] = log_of(loop).list_runs(ticket_id="T01")
    assert run.status is RunStatus.PAUSED
    nothing_is_stuck(loop, project)

    loop.resume("demo")
    loop.wait("demo", 60)
    [run] = log_of(loop).list_runs(ticket_id="T01")
    assert (run.status, run.reason) == (
        RunStatus.BLOCKED,
        "merge conflict with main in: hello.py",
    )
    loop.unblock("demo", "T01", NOTE)
    loop.wait("demo", 60)
    assert status(loop, "T01") == ["done"]
    assert run_git(repo, "show", "main:hello.py").strip() == "x = 2"


def test_a_resolved_conflict_is_not_looked_for_again_after_a_gate_retry(
    make_loop: LoopFactory, transcripts: Transcripts, repo: Path
) -> None:
    """Nor is a line that only looks like a marker."""
    solved = transcripts.implement({"hello.py": "x = 2\n"})
    text = '"""\nTitle\n=======\n"""\nx = 3\n'
    retried = transcripts.implement({"hello.py": text})
    gates = [PASSING, failing("t::x"), PASSING]
    loop = conflict(make_loop, transcripts, repo, solved, retried, gates=gates)
    assert status(loop, "T01") == ["done"]
    [run] = log_of(loop).list_runs(ticket_id="T01")
    kinds = [a.kind.value for a in log_of(loop).list_attempts(run.id)]
    assert kinds == ["initial", "conflict_retry", "gate_retry"]
    assert run_git(repo, "show", "main:hello.py").strip() == text.strip()


# --- starting ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("errors", "ends"),
    [(("boom", "boom"), ["paused", "blocked"]), (("boom", "pop", "boom"), ["paused"] * 3)],
    ids=["the same twice", "another in between"],
)
def test_the_same_error_twice_while_starting_blocks(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    errors: tuple[str, ...],
    ends: list[str],
) -> None:
    loop, left = make_loop([])[0], [RuntimeError(text) for text in errors]
    loop.agents = working(transcripts, ".")
    real = WorktreeManager.create

    def create(self: WorktreeManager, *args: Any) -> Worktree:
        if left:
            raise left.pop(0)
        return real(self, *args)

    monkeypatch.setattr(WorktreeManager, "create", create)
    found = []
    for n in range(len(errors)):
        loop.resume("demo") if n else loop.start("demo", ticket_id="T01")
        loop.wait("demo", 60)
        [run] = log_of(loop).list_runs(ticket_id="T01")
        found.append(run.status.value)
        nothing_is_stuck(loop, project)
    assert found == ends
    if ends[-1] == "blocked":
        loop.unblock("demo", "T01", NOTE)
    else:
        loop.resume("demo")
    loop.wait("demo", 60)
    assert merged(loop) == ["T01"]


def test_five_tickets_where_two_cannot_start(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    projects_dir: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limits(projects_dir, unattended=True)
    for ticket_id in ("T04", "T05"):
        write_ticket(project, ticket_id)
    commit_file(repo, "tests/acceptance/T03.yaml", "ticket: T03\n", "broken cases")
    loop = make_loop([])[0]
    loop.agents = working(transcripts, "...")
    broken = failing_for(WorktreeManager.create, "T02", GitError("no space left"), times=9)
    monkeypatch.setattr(WorktreeManager, "create", broken)
    loop.start("demo", "all")
    loop.wait("demo", 60)

    assert merged(loop) == ["T01", "T04", "T05"]
    assert status(loop, "T02", "T03") == ["blocked", "awaiting_approval"]
    assert [len(log_of(loop).list_runs(ticket_id=t)) for t in ("T02", "T03")] == [1, 1]
    nothing_is_stuck(loop, project)


# --- the end ----------------------------------------------------------------------------------


def test_a_worktree_that_stays_after_a_merge_leaves_the_ticket_done(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    repo: Path,
    worktrees: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = make_loop([], integrator=LocalIntegrator())[0]
    loop.agents = working(transcripts, ".")
    locked = failing_for(WorktreeManager.teardown, "T01", PermissionError("in use"))
    monkeypatch.setattr(WorktreeManager, "teardown", locked)
    loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)

    nothing_is_stuck(loop, project)
    assert status(loop, "T01") == ["done"]
    left = str(worktrees / "demo" / "T01")
    assert any(left in text for _, text in loop.current("demo").phases)
    assert run_git(repo, "show", "main:hello.py").strip() == "x = 1"

    write_ticket(project, "T01")  # asked for again by hand
    run_git(repo, "tag", "--delete", "ticket/T01")
    loop.agents = Agents(
        FakeRunner([transcripts.implement({"hello.py": "x = 5\n"})]),
        FakeRunner([transcripts.review("approve")]),
    )
    loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    assert run_git(repo, "show", "main:hello.py").strip() == "x = 5"
    assert not Path(left).exists()


def test_a_cancel_whose_attempts_cannot_be_kept_loses_nothing(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    worktrees: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = make_loop([], gates=[failing("t::x"), PASSING])[0]
    asked: list[int] = []

    def cancel_second(_policy: AgentPolicy) -> None:
        asked.append(1)
        if len(asked) == 2:
            loop.cancel("demo")

    def no_ref(*_args: object) -> None:
        raise GitError("cannot lock ref")

    loop.agents = working(transcripts, "..", cancel_second)
    with monkeypatch.context() as patch:
        patch.setattr(kept, "keep_branch", no_ref)
        run = loop.start("demo", ticket_id="T01")
        loop.wait("demo", 60)
    nothing_is_stuck(loop, project)
    assert log_of(loop).get_run(run.id).status is RunStatus.CANCELLED
    left = worktrees / "demo" / "T01"
    assert left.is_dir() and loop.kept("demo") == []
    assert any("cannot lock ref" in text for _, text in loop.current("demo").phases)
    assert keep_for(log_of(loop))("T01")  # a restart doesn't remove it either

    loop.agents = working(transcripts, ".")
    loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    assert merged(loop) == ["T01"]
    assert not left.exists() or not keep_for(log_of(loop))("T01")


def test_a_block_removes_nothing(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = make_loop([])[0]
    loop.agents = working(transcripts, "x")
    with monkeypatch.context() as patch:
        locked = failing_for(WorktreeManager.teardown, "T01", PermissionError("in use"), 9)
        patch.setattr(WorktreeManager, "teardown", locked)
        loop.start("demo", ticket_id="T01")
        loop.wait("demo", 60)
    nothing_is_stuck(loop, project)
    assert status(loop, "T01") == ["blocked"]
    loop.agents = working(transcripts, ".")
    loop.unblock("demo", "T01", NOTE)
    loop.wait("demo", 60)
    assert merged(loop) == ["T01"]


def test_an_error_after_the_merge_is_finished_by_a_resume(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = make_loop([], integrator=LocalIntegrator())[0]
    loop.agents = working(transcripts, ".")
    real, left = integration.set_status, [OSError("disk full")]

    def set_status(*args: Any, **kwargs: Any) -> None:
        if left:
            raise left.pop()
        real(*args, **kwargs)

    monkeypatch.setattr(integration, "set_status", set_status)
    loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    nothing_is_stuck(loop, project)
    merge = run_git(repo, "rev-parse", "main")
    assert run_git(repo, "show", "main:hello.py").strip() == "x = 1"  # it is merged already

    loop.resume("demo")
    loop.wait("demo", 60)
    assert status(loop, "T01") == ["done"]
    assert run_git(repo, "rev-parse", "main") == merge
    nothing_is_stuck(loop, project)


LAST_STEPS = ("put_right", "record_phase", "finish", "get_run", "_release", "go_on")


@pytest.mark.parametrize("step", LAST_STEPS)
def test_each_last_step_is_tried_alone(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
) -> None:
    limits(projects_dir, unattended=True)
    loop = make_loop([])[0]
    loop.agents = working(transcripts, "...")
    owner: Any = {
        "put_right": standing,
        "record_phase": finishing,
        "finish": unattended.Session,
        "get_run": RunLog,
        "_release": RunLoop,
        "go_on": finishing.confirming,
    }[step]
    real, hit = getattr(owner, step), []

    def fail(*args: Any, **kwargs: Any) -> Any:
        if sys._getframe(1).f_code.co_filename.endswith("finishing.py") and not hit:
            hit.append(step)
            if step == "_release":  # the lock's own release failed after the fact
                real(*args, **kwargs)
            raise OSError("no")
        return real(*args, **kwargs)

    def broken(*_args: object) -> None:
        raise RuntimeError("no such object")

    if step == "record_phase":
        monkeypatch.setattr(worker, "_following", broken)
    monkeypatch.setattr(owner, step, fail)
    if step == "go_on":
        broke = failing_for(WorktreeManager.create, "T01", RuntimeError("no start"))
        monkeypatch.setattr(WorktreeManager, "create", broke)
    loop.start("demo", "all")
    loop.wait("demo", 60)
    assert hit == [step]
    assert lock_is_free(project)
    nothing_is_stuck(loop, project)


def test_a_run_log_that_cannot_be_written_still_frees_the_project(
    start_daemon: Start,
    transcripts: Transcripts,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop = start_daemon([])
    dead = pytest.MonkeyPatch()

    def no_write(_self: RunLog) -> Any:
        raise sqlite3.OperationalError("disk I/O error")

    loop.agents = working(
        transcripts, ".", lambda _policy: dead.setattr(RunLog, "transaction", no_write)
    )
    run = loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    dead.undo()
    assert lock_is_free(project) and not loop.active("demo")
    assert log_of(loop).get_run(run.id).status is RunStatus.RUNNING

    after = start_daemon([])
    after.agents = working(transcripts, ".")
    assert log_of(after).get_run(run.id).status is RunStatus.INTERRUPTED
    after.resume("demo", run.id)
    after.wait("demo", 60)
    nothing_is_stuck(after, project)
    assert status(after, "T01") == ["done"]


@pytest.mark.parametrize(
    ("ended", "fits"),
    [
        (RunStatus.DONE, "done"),
        (RunStatus.BLOCKED, "blocked"),
        (RunStatus.CANCELLED, "ready"),
        (RunStatus.AWAITING_APPROVAL, "awaiting_approval"),
    ],
)
def test_a_restart_lets_the_ticket_follow_its_run(
    start_daemon: Start, project: Path, ended: RunStatus, fits: str
) -> None:
    """A stop between the two: the run is recorded first."""
    loop = start_daemon([])
    run = log_of(loop).start_run("T01")
    log_of(loop).set_run_status(run.id, ended, "why")
    write_ticket(project, "T01", status="running")
    assert status(start_daemon([]), "T01") == [fits]


# --- notes and the summary ----------------------------------------------------------------------


class Holding:
    """Every ticket waits for a person."""

    def integrate(self, _ctx: RunContext) -> IntegrationResult:
        return IntegrationResult(IntegrationStatus.HELD, "waits")


@pytest.mark.parametrize("letter", ["a", "🦊", "\x01"], ids=["ascii", "four-byte", "escaped"])
@pytest.mark.parametrize("way", ["reject", "unblock", "queue"])
def test_a_note_has_at_most_20_000_characters(
    make_loop: LoopFactory, transcripts: Transcripts, project: Path, way: str, letter: str
) -> None:
    loop = make_loop([], integrator=Holding())[0]
    loop.agents = working(transcripts, "." if way == "reject" else "x")
    loop.start("demo", ticket_id="T01")
    loop.wait("demo", 60)
    before = status(loop, "T01")

    def send(note: str) -> None:
        if way == "reject":
            loop.reject("demo", "T01", note)
        elif way == "unblock":
            loop.unblock("demo", "T01", note)
        else:
            unblock_several(loop, "demo", ["T01"], note, then="stop")

    with pytest.raises(RunLoopError) as refused:
        send(letter * 20_001)
    assert str(refused.value) == "The note is too long: 20,000 characters at most"
    assert status(loop, "T01") == before
    nothing_is_stuck(loop, project)

    loop.agents = working(transcripts, ".")
    send("a" + letter * 19_998 + "a \n")  # the space around it doesn't count
    loop.wait("demo", 60)
    nothing_is_stuck(loop, project)
    assert status(loop, "T01") == ["awaiting_approval"]


def test_a_summary_of_300_tickets_fits(
    registry: RunRegistry, project: Path, projects_dir: Path
) -> None:
    log = registry.get("demo").run_log
    run = log.start_run("T01")
    settings = load_project("demo", projects_dir=projects_dir)
    place = RunPlace(settings, project, projects_dir, run, log)
    session = unattended.Session(None, None)
    rows = [
        {
            "ticket_id": f"T{n:03d}",
            "status": "done" if n % 10 == 0 else "blocked",
            "reason": "🦊" * 3_000,
            "attempts": 1,
            "overload_pauses": 0,
            "tokens": 5,
        }
        for n in range(1, 301)
    ]
    ceilings = {
        "budget_tokens": None,
        "budget_minutes": None,
        "spent_tokens": 0,
        "worked_minutes": 1.0,
        "hit": None,
    }

    def recorded(rows: list[dict[str, Any]]) -> dict[str, Any]:
        data = {"tickets": rows, "ceilings": ceilings, "hold": False, "follow_ups": 0}
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(unattended, "summary", lambda *_args: data)
            unattended.record_summary(place, session)
        return log.events_since(0, limit=100_000)[-1].payload

    short = recorded(rows[:40])  # cut reasons are enough
    assert len(short["summary"]["tickets"]) == 40
    assert all(len(row["reason"]) <= 200 for row in short["summary"]["tickets"])
    assert "more" not in short["text"]

    full = recorded(rows)
    shown, more = full["summary"]["tickets"], full["summary"]["tickets_more"]
    assert full["summary"]["done_more"] == 30 and len(shown) + more == 270
    assert shown and all(row["status"] == "blocked" for row in shown)
    assert f"  and {more} more; see spool tickets list demo" in full["text"]
    assert "  30 done" in full["text"]

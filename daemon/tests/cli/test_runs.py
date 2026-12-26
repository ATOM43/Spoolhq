"""`spool runs list|show`: read-only views of a project's run log."""

import json
from pathlib import Path

from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.gates import Coverage
from spoolhq.services.runs import (
    ArtifactName,
    AttemptKind,
    AttemptStatus,
    EventKind,
    RunLog,
    RunStatus,
    record_commands,
    record_failure,
    record_lock,
    record_prompt,
    record_repair,
    state_db_path,
    write_artifact,
)
from tests.conftest import FixedClock

runner = CliRunner()


def seed(workspace: Path, clock: FixedClock) -> tuple[int, int]:
    """Run 1 (T04): two attempts, done. Run 2 (T05): one attempt, still running."""
    with RunLog(workspace, clock=clock, daemon_instance="old") as log:
        first = log.start_run("T04")
        a1 = log.start_attempt(first.id, AttemptKind.INITIAL, backend="claude", model="m1")
        log.record_usage(a1.id, 100, 50, 1500, cache_read_tokens=80)
        log.finish_attempt(a1.id, AttemptStatus.GATES_FAILED)
        a2 = log.start_attempt(first.id, AttemptKind.GATE_RETRY)
        log.record_usage(a2.id, 10, 5)
        log.finish_attempt(a2.id, AttemptStatus.APPROVED)
        log.set_run_status(first.id, RunStatus.DONE)
        second = log.start_run("T05")
        log.start_attempt(second.id, AttemptKind.INITIAL)
        return first.id, second.id


def test_runs_list_shows_newest_first(workspace: Path, clock: FixedClock) -> None:
    first, second = seed(workspace, clock)

    result = runner.invoke(app, ["runs", "list", "demo"])

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].split() == [
        "ID",
        "TICKET",
        "STATUS",
        "STARTED",
        "ATTEMPTS",
        "TOKENS",
        "WEIGHTED",
    ]
    assert lines[1].split() == [str(second), "T05", "running", lines[1].split()[3], "1", "0", "0"]
    # 165 raw; the 80 cache reads count 8, so 165 - 80 + 8 = 93 weighted.
    assert lines[2].split() == [
        str(first),
        "T04",
        "done",
        "2026-10-18T09:00:00.000Z",
        "2",
        "165",
        "93",
    ]


def test_runs_list_filters_by_ticket(workspace: Path, clock: FixedClock) -> None:
    seed(workspace, clock)
    result = runner.invoke(app, ["runs", "list", "demo", "--ticket", "T04"])
    assert result.exit_code == 0, result.output
    assert "T04" in result.output
    assert "T05" not in result.output

    result = runner.invoke(app, ["runs", "list", "demo", "--ticket", "T99"])
    assert result.exit_code == 0
    assert result.output.strip() == "No runs of T99 yet."

    result = runner.invoke(app, ["runs", "list", "demo", "--ticket", "../x"])
    assert result.exit_code == 1
    assert "invalid ticket id" in result.output


def test_runs_show_lists_attempts_with_folders(workspace: Path, clock: FixedClock) -> None:
    first, _ = seed(workspace, clock)
    with RunLog(workspace, clock=clock, daemon_instance="x") as log:
        attempt = log.list_attempts(first)[0]
        record_failure(log, attempt, {"class": "lint", "failed": ["lint"], "stop": "no_progress"})
        record_repair(log, attempt, {"command": "just fmt", "files": [], "gates_passed": False})

    result = runner.invoke(app, ["runs", "show", "demo", str(first)])

    assert result.exit_code == 0, result.output
    out = result.output
    assert f"id:         {first}" in out
    assert "ticket:     T04" in out
    assert "status:     done" in out
    assert "tokens:     110 in · 55 out · 80 cache reads · 93 weighted" in out
    assert "cost:       $0.001500" in out
    assert "Attempts (2):" in out
    attempt_lines = [line.split() for line in out.splitlines() if "runs/T04/" in line]
    assert attempt_lines == [
        [
            "1",
            "initial",
            "gates_failed",
            "lint(no_progress)+repair",
            "100",
            "50",
            "$0.001500",
            "runs/T04/001",
        ],
        ["2", "gate_retry", "approved", "-", "10", "5", "-", "runs/T04/002"],
    ]
    assert "Dependencies:" not in out


def test_runs_show_says_when_the_agent_never_started(workspace: Path, clock: FixedClock) -> None:
    with RunLog(workspace, clock=clock, daemon_instance="x") as log:
        run = log.start_run("T07")
        blocked = log.start_attempt(run.id, AttemptKind.INITIAL)
        log.finish_attempt(blocked.id, AttemptStatus.ERROR)
        failed = log.start_attempt(run.id, AttemptKind.PR_CHANGES)
        record_prompt(log, failed, "Do it.")
        log.finish_attempt(failed.id, AttemptStatus.ERROR)
        lock = log.start_attempt(run.id, AttemptKind.LOCK)
        record_lock(log, lock, {"status": "locked", "dependencies": []})
        log.finish_attempt(lock.id, AttemptStatus.ERROR)

    out = runner.invoke(app, ["runs", "show", "demo", str(run.id)]).output

    lines = [line for line in out.splitlines() if "runs/T07/" in line]
    assert ["the agent never started" in line for line in lines] == [True, False, False]


def test_runs_show_marks_spoolhqs_lock_and_lists_dependencies(
    workspace: Path, clock: FixedClock
) -> None:
    first, _ = seed(workspace, clock)
    with RunLog(workspace, clock=clock, daemon_instance="x") as log:
        held, locked = log.list_attempts(first)
        change = {"manifest": "package.json", "name": "left-pad", "before": None, "after": "1.3.0"}
        record_failure(log, held, {"class": "lockfile_edited", "failed": ["pnpm-lock.yaml"]})
        record_lock(log, held, {"status": "lockfile_edited", "files": ["pnpm-lock.yaml"]})
        record = {"status": "locked", "dependencies": [change], "commit": "1a2b3c4d5e"}
        record_lock(log, locked, record)

    out = runner.invoke(app, ["runs", "show", "demo", str(first)]).output

    rows = [line.split() for line in out.splitlines() if "runs/T04/" in line]
    assert [row[3] for row in rows] == ["lockfile_edited", "+lock"]
    assert "Dependencies:" in out
    assert "  1  the agent edited lockfiles, refused · pnpm-lock.yaml" in out
    assert (
        "  2  lockfiles written and committed by SpoolHQ · left-pad 1.3.0 in package.json · "
        "SpoolHQ commit 1a2b3c4"
    ) in out


def test_runs_show_counts_failed_commands_apart_from_denials(
    workspace: Path, clock: FixedClock
) -> None:
    first, _ = seed(workspace, clock)
    with RunLog(workspace, clock=clock, daemon_instance="x") as log:
        codex, claude = log.list_attempts(first)
        failed = [
            {"command": "just lint", "exit_code": 1, "output": "x"},
            {"command": "just test", "exit_code": 130, "output": "y"},
        ]
        record_commands(log, codex, {"failed": failed, "denied": []})
        warnings = ["The agent couldn't run just test: …"]
        denied = {"failed": [], "denied": ["curl x"], "warnings": warnings}
        record_commands(log, claude, denied)

    out = runner.invoke(app, ["runs", "show", "demo", str(first)]).output

    assert "Agent commands:" in out
    assert "  1  2 failed · 0 denied" in out
    assert "     failed (exit 1): just lint" in out
    assert "     failed (exit 130): just test" in out
    assert "  2  0 failed · 1 denied" in out
    assert "     denied: curl x" in out
    assert "     warning: The agent couldn't run just test: …" in out
    assert out.count("warning:") == 1
    assert "denied: just" not in out
    assert "interrupted" not in out  # none recorded


def test_runs_show_lists_interrupted_commands_with_their_duration(
    workspace: Path, clock: FixedClock
) -> None:
    first, _ = seed(workspace, clock)
    with RunLog(workspace, clock=clock, daemon_instance="x") as log:
        codex, claude = log.list_attempts(first)
        stopped = [
            {"command": "just test", "exit_code": 130, "duration_s": 74.6},
            {"command": "just lint", "exit_code": 143, "duration_s": None},
        ]
        failed = [{"command": "just smoke", "exit_code": 1, "output": "x"}]
        record_commands(log, codex, {"failed": failed, "interrupted": stopped, "denied": []})

    out = runner.invoke(app, ["runs", "show", "demo", str(first)]).output

    assert "  1  1 failed · 0 denied · 2 interrupted" in out
    assert "     failed (exit 1): just smoke" in out
    assert "     interrupted by a signal (exit 130, after 75 s): just test" in out
    assert "     interrupted by a signal (exit 143): just lint" in out
    assert "killed" not in out


def test_runs_show_prints_each_coverage_check_and_the_marks_rise(
    workspace: Path, clock: FixedClock
) -> None:
    first, _ = seed(workspace, clock)
    before = runner.invoke(app, ["runs", "show", "demo", str(first)])
    assert "overage" not in before.output
    failed, passed = Coverage(98.3, 99.4), Coverage(99.6, 99.4)
    with RunLog(workspace, clock=clock, daemon_instance="x") as log:
        for attempt, check in zip(log.list_attempts(first), (failed, passed), strict=True):
            data = {"passed": False, "results": [], "coverage_check": check.record()}
            write_artifact(attempt, ArtifactName.GATES, json.dumps(data))
        payload = {"commit": "abc", "coverage_mark": 99.6, "coverage_mark_before": 99.4}
        log.append_event(first, EventKind.INTEGRATE, payload)
    result = runner.invoke(app, ["runs", "show", "demo", str(first)])
    assert result.exit_code == 0, result.output
    assert f"1  ✗ {failed.text}" in result.output
    assert f"2  ✓ {passed.text}" in result.output
    assert "coverage mark: 99.4% → 99.6%" in result.output


def test_runs_show_a_run_without_attempts(workspace: Path, clock: FixedClock) -> None:
    with RunLog(workspace, clock=clock, daemon_instance="x") as log:
        run = log.start_run("T04")
    result = runner.invoke(app, ["runs", "show", "demo", str(run.id)])
    assert result.exit_code == 0, result.output
    assert "Attempts: none" in result.output
    assert "cost:       -" in result.output


def test_unknown_run_exits_1(workspace: Path, clock: FixedClock) -> None:
    result = runner.invoke(app, ["runs", "show", "demo", "99"])
    assert result.exit_code == 1
    assert result.output.strip() == "error: run 99 not found"

    seed(workspace, clock)
    result = runner.invoke(app, ["runs", "show", "demo", "99"])
    assert result.exit_code == 1
    assert result.output.strip() == "error: run 99 not found"


def test_unknown_project_exits_1(projects_dir: Path) -> None:
    for command in (["runs", "list", "nope"], ["runs", "show", "nope", "1"]):
        result = runner.invoke(app, command)
        assert result.exit_code == 1
        assert result.output.strip() == f"error: no project 'nope' in {projects_dir}"
    result = runner.invoke(app, ["runs", "list", "../etc"])
    assert result.exit_code == 1
    assert "invalid project name" in result.output


def test_project_without_runs(workspace: Path) -> None:
    result = runner.invoke(app, ["runs", "list", "demo"])
    assert result.exit_code == 0
    assert result.output.strip() == "No runs in 'demo' yet."
    assert not state_db_path(workspace).exists()


def test_corrupt_database_exits_1(workspace: Path) -> None:
    path = state_db_path(workspace)
    path.parent.mkdir()
    path.write_text("not a database\n" * 50, encoding="utf-8")
    result = runner.invoke(app, ["runs", "list", "demo"])
    assert result.exit_code == 1
    assert result.output.strip() == (
        "error: state.db: not a SpoolHQ database (file is not a database)"
    )


def test_reading_never_recovers_a_stale_run(workspace: Path, clock: FixedClock) -> None:
    _, stale = seed(workspace, clock)
    before = state_db_path(workspace).read_bytes()

    for command in (["runs", "list", "demo"], ["runs", "show", "demo", str(stale)]):
        result = runner.invoke(app, command)
        assert result.exit_code == 0, result.output
        assert "running" in result.output

    with RunLog.open_read_only(workspace) as reader:
        run = reader.get_run(stale)
        assert run.status is RunStatus.RUNNING
        assert run.ended_at is None
        assert len(reader.events_since(0)) == 8
    assert state_db_path(workspace).read_bytes() == before


RESOLUTION = {
    "attempt": 2,
    "fingerprint": "review:item 3",
    "block": "no progress: attempts 1 and 2 failed the same way, review (item 3)",
    "status": "applied",
    "reason": "A row without an origin revision has nothing to link to.",
    "changes": [{"what": "item 3", "before": "Each row links", "after": "Each full row links"}],
    "commit": "1a2b3c4d5e6f",
    "ignored": [],
}


def test_runs_show_lists_what_the_resolver_changed_on_the_ticket(
    workspace: Path, clock: FixedClock
) -> None:
    first, second = seed(workspace, clock)
    with RunLog(workspace, clock=clock, daemon_instance="x") as log:
        log.append_event(first, EventKind.RESOLUTION, RESOLUTION)

    out = runner.invoke(app, ["runs", "show", "demo", str(first)]).output

    assert (
        "⚠ Changed by SpoolHQ's resolver\n"
        f"  run {first}, after attempt 2: changed item 3 · commit 1a2b3c4\n"
        "    blocked on: no progress: attempts 1 and 2 failed the same way, review (item 3)\n"
        "    why: A row without an origin revision has nothing to link to.\n"
        "    item 3\n"
        "      before: Each row links\n"
        "      after:  Each full row links\n"
    ) in out
    other = runner.invoke(app, ["runs", "show", "demo", str(second)]).output
    assert "resolver" not in other

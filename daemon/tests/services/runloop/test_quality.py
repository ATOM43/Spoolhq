"""The test guard and secret scan through whole runs: a found secret goes back to the
implementer and is stored nowhere, and the coverage high-water mark is the best of the
recent merges."""

import dataclasses
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from spoolhq.services.gates import Coverage, GateRun, GateStatus
from spoolhq.services.projects import Commands, load_project, save_project
from spoolhq.services.projects.commands_check import FailedCheck, failed_checks, record_checks
from spoolhq.services.projects.model import GatesSettings
from spoolhq.services.runloop import LocalIntegrator
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.quality import _coverage, _unchecked_cases, record_merge
from spoolhq.services.runs import (
    ArtifactName,
    AttemptKind,
    CoverageMark,
    EventKind,
    RunLog,
    RunRegistry,
    RunStatus,
    attempt_dir,
    coverage_mark,
    mark_resets,
    reset_mark,
    state_db_path,
    write_artifact,
)
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts, gate_result
from tests.services.runloop.test_notes_files import loop_prompts, outcome, run

KEY = "sk-ant-" + "api03-Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2"
RANDOM = "q8Zr2Lx0Vb7Nw4Kp1Ts9Hd3Fy6Jm5Gc0Ua"


def stored_texts(registry: RunRegistry, project: Path) -> list[str]:
    """Every event payload, every file under the workspace's runs and state folders (the
    database and its WAL as bytes) and the run reasons."""
    log = registry.get("demo").run_log
    texts = [json.dumps(e.payload, ensure_ascii=False) for e in log.events_since(0, limit=100_000)]
    texts += [str(run.reason) for run in log.list_runs()]
    folders = [project / "runs", state_db_path(project).parent]
    for path in (p for folder in folders for p in folder.rglob("*") if p.is_file()):
        texts.append(path.read_bytes().decode("utf-8", errors="replace"))
    return texts


def gates_json(registry: RunRegistry, index: int = 0, run_index: int = 0) -> dict[str, object]:
    log = registry.get("demo").run_log
    attempt = log.list_attempts(log.list_runs()[run_index].id)[index]
    text = (attempt_dir(attempt.workspace, attempt) / "gates.json").read_text("utf-8")
    return dict(json.loads(text))


@pytest.mark.integration
def test_a_secret_goes_back_without_being_printed(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    project: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    received = registry.get("demo").bus.subscribe(maxsize=100_000)
    leaky = transcripts.implement({"config.py": f'API = "{KEY}"\n'})
    fixed = transcripts.implement({"config.py": 'import os\nAPI = os.environ["API"]\n'})
    loop, _ = make_loop(
        [leaky, fixed],
        [transcripts.review("approve", file="config.py")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    status, reason, attempts = outcome(registry)
    assert (status, attempts) == (
        RunStatus.DONE,
        [("initial", "gates_failed"), ("gate_retry", "approved")],
    )
    first = gates_json(registry)
    results = {r["name"]: r for r in first["results"]}  # type: ignore[attr-defined]
    message = "Possible secret in config.py:1 (Anthropic key)"
    assert results["secret_scan"]["status"] == "failed"
    assert results["secret_scan"]["excerpt"] == message
    note = "Coverage not compared: no gates.coverage_report in project.yaml"
    assert results["test_guard"]["excerpt"] == note
    assert message in loop_prompts(loop)[1]
    # The reviewer only ever saw the fixed attempt.
    assert len(loop.agents.reviewer.calls) == 1  # type: ignore[attr-defined]
    streamed = []
    while (event := received.get(timeout=0)) is not None:
        streamed.append(json.dumps(event.payload))
    assert streamed
    texts = [*stored_texts(registry, project), *streamed, caplog.text, loop_prompts(loop)[1]]
    assert all(KEY not in text for text in texts)
    assert any("[redacted: Anthropic key]" in text for text in texts)


@pytest.mark.integration
def test_a_high_entropy_value_is_redacted_after_the_scan_finds_it(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    project: Path,
) -> None:
    leaky = transcripts.implement({"config.py": f'blob = "{RANDOM}"\n'})
    fixed = transcripts.implement({"config.py": "blob = None\n"})
    loop, _ = make_loop(
        [leaky, fixed],
        [transcripts.review("approve", file="config.py")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    status, _, attempts = outcome(registry)
    assert (status, attempts[0]) == (RunStatus.DONE, ("initial", "gates_failed"))
    texts = stored_texts(registry, project)
    assert all(RANDOM not in text for text in texts)
    log = registry.get("demo").run_log
    first = log.list_attempts(log.list_runs()[0].id)[0]
    diff = (attempt_dir(first.workspace, first) / "diff.patch").read_text("utf-8")
    assert '+blob = "[redacted: high-entropy string]"' in diff


def set_coverage_report(projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.gates.coverage_report = "coverage.xml"
    save_project(settings, projects_dir=projects_dir)


def report(rate: str) -> dict[str, str]:
    return {"coverage.xml": f'<?xml version="1.0" ?>\n<coverage line-rate="{rate}">\n'}


@pytest.mark.integration
def test_the_first_merge_sets_the_mark_and_a_drop_goes_back(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
    project: Path,
) -> None:
    set_coverage_report(projects_dir)
    first, _ = make_loop(
        [transcripts.implement(report("0.912"))],
        [transcripts.review("approve", file="coverage.xml")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(first)
    guard = {r["name"]: r for r in gates_json(registry)["results"]}["test_guard"]  # type: ignore[attr-defined]
    assert guard["excerpt"] == (
        "Coverage passed, 91.2 points to spare: "
        "measured 91.2%, high-water mark none yet, tolerance 1.0 points, floor 0%"
    )
    log = registry.get("demo").run_log
    assert mark(log) == 91.2
    assert "T01 · coverage · high-water mark none → 91.2%" in phases(log)

    dropped = transcripts.implement(report("0.884"))
    kept = transcripts.implement(report("0.909"))
    second, _ = make_loop(
        [dropped, kept],
        [transcripts.review("approve", file="coverage.xml")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(second)
    prompt = loop_prompts(second)[1]
    assert "the lowest that passes is 90.2%" in prompt
    assert "A test written only to move the percentage" in prompt
    assert "A test written only to move the percentage" not in loop_prompts(second)[0]
    latest = log.list_runs()[0]
    assert latest.status is RunStatus.DONE
    assert mark(log) == 91.2  # 90.9 landed within the tolerance
    assert mark_resets(log) == []
    # The mark is in the workspace's run history, outside every worktree.
    worktree = second.agents.implementer.calls[0][1].worktree  # type: ignore[attr-defined]
    assert state_db_path(project).is_file()
    assert not state_db_path(project).resolve().is_relative_to(worktree.resolve())


def phases(log: RunLog) -> list[str]:
    events = log.events_since(0, limit=100_000)
    return [str(e.payload["text"]) for e in events if e.kind is EventKind.RUN_PHASE]


def coverage_ctx(
    worktree: Path, run_log: RunLog, report: str | None, floor: float = 0, window: int = 5
) -> RunContext:
    gates = SimpleNamespace(
        coverage_report=report, coverage_tolerance=1.0, coverage_floor=floor, coverage_window=window
    )
    ctx = SimpleNamespace(
        project=SimpleNamespace(gates=gates),
        worktree=SimpleNamespace(path=worktree),
        workspace=run_log.workspace,
        run_log=run_log,
    )
    return cast(RunContext, ctx)


PASSED_TEST = GateRun((gate_result("test", GateStatus.PASSED),))
MISSING = "Coverage report coverage.xml wasn't written; the test command must write it"


@pytest.fixture
def log(registry: RunRegistry) -> RunLog:
    return registry.get("demo").run_log


def mark(log: RunLog, window: int = 5) -> float | None:
    return coverage_mark(log, window).value


def merge(log: RunLog, total: float, ticket: str = "T01", window: int = 5) -> dict[str, object]:
    """Land a ticket whose gates measured ``total``; its ``integrate`` payload."""
    run = log.start_run(ticket)
    attempt = log.start_attempt(run.id, AttemptKind.INITIAL)
    write_artifact(attempt, ArtifactName.GATES, json.dumps({"coverage": total}))
    log.finish_attempt(attempt.id, "approved")
    log.set_run_status(run.id, RunStatus.DONE)
    record_merge(log, run.id, ticket, {"commit": "abc"}, window)
    events = log.events_since(0, run_id=run.id, limit=1_000)
    return next(dict(e.payload) for e in events if e.kind is EventKind.INTEGRATE)


def measure(worktree: Path, log: RunLog, total: float, window: int = 5) -> Coverage:
    """The check of a ticket whose test command reported ``total``."""
    text = json.dumps({"totals": {"percent_covered": total}})
    (worktree / "coverage.json").write_text(text, encoding="utf-8")
    return _coverage(
        coverage_ctx(worktree, log, "coverage.json", floor=85, window=window), PASSED_TEST
    )


def test_a_merge_above_the_mark_raises_it_and_says_so(tmp_path: Path, log: RunLog) -> None:
    assert merge(log, 99.4) == {
        "commit": "abc",
        "coverage": 99.4,
        "coverage_mark": 99.4,
        "coverage_mark_before": None,
    }
    assert measure(tmp_path, log, 99.6).state == "passed"
    assert mark(log) == 99.4  # measuring alone moves nothing
    raised = merge(log, 99.6, "T02")
    assert (raised["coverage_mark_before"], raised["coverage_mark"]) == (99.4, 99.6)
    assert mark(log) == 99.6
    assert "T02 · coverage · high-water mark 99.4% → 99.6%" in phases(log)


def test_a_merge_below_the_mark_does_not_lower_it(log: RunLog) -> None:
    merge(log, 99.4)
    assert merge(log, 98.8, "T02") == {"commit": "abc", "coverage": 98.8}
    assert mark(log) == 99.4


def test_a_merge_forgets_the_failed_check_of_a_gate_that_passed(log: RunLog) -> None:
    now = Commands(lint="just lint", test="just test")
    data = {"status": "failed", "commit": "c", "time": "t", "output": ""}
    failed = [
        FailedCheck.model_validate({**data, "gate": gate, "command": f"just {gate}"})
        for gate in ("lint", "test")
    ]
    record_checks(log.workspace, failed=failed)
    run = log.start_run("T01")
    attempt = log.start_attempt(run.id, AttemptKind.INITIAL)
    results = [
        {"name": "lint", "command": "just lint", "status": "failed"},
        {"name": "test", "command": "just test", "status": "passed"},
    ]
    write_artifact(attempt, ArtifactName.GATES, json.dumps({"results": results}))
    log.finish_attempt(attempt.id, "approved")
    log.set_run_status(run.id, RunStatus.DONE)
    assert len(failed_checks(log.workspace, now)) == 2
    record_merge(log, run.id, "T01", {"commit": "abc"}, 5)
    assert [e.gate for e in failed_checks(log.workspace, now)] == ["lint"]


def test_the_mark_is_the_best_of_the_window_and_an_old_best_ages_out(log: RunLog) -> None:
    for number, total in enumerate((100, 99.5, 99.0, 98.9, 98.8), 1):
        merge(log, total, f"T{number:02}")
    assert coverage_mark(log, 5) == CoverageMark(100, 5)
    sixth = merge(log, 98.8, "T06")
    assert coverage_mark(log, 5) == CoverageMark(99.5, 5)
    # The move is recorded, not silent.
    assert (sixth["coverage_mark_before"], sixth["coverage_mark"]) == (100, 99.5)
    assert "T06 · coverage · high-water mark 100% → 99.5%" in phases(log)


def test_a_short_history_uses_what_there_is(tmp_path: Path, log: RunLog) -> None:
    assert coverage_mark(log, 5) == CoverageMark(None, 0)
    assert measure(tmp_path, log, 85.1).state == "passed"  # no mark: only the floor applies
    for number, total in enumerate((98.0, 99.0, 98.5), 1):
        merge(log, total, f"T{number:02}")
    assert coverage_mark(log, 5) == CoverageMark(99.0, 3)
    assert coverage_mark(log, 1) == CoverageMark(98.5, 1)  # the last merge's


DEFAULT_WINDOW = GatesSettings().coverage_window


def test_dogfood_run_2_one_early_100_then_98_84s(tmp_path: Path, log: RunLog) -> None:
    """One 100% on a nearly empty project, then nothing but 98.84%. While the 100 is in the
    window, 98.84 is 1.16 below it and fails; the window bounds how long that lasts."""
    merge(log, 100, window=DEFAULT_WINDOW)
    states = []
    for number in range(2, 6):
        states.append(measure(tmp_path, log, 98.84, DEFAULT_WINDOW).state)
        merge(log, 98.84, f"T{number:02}", DEFAULT_WINDOW)
    assert states == ["failed", "failed", "failed", "passed"]
    assert mark(log, DEFAULT_WINDOW) == 98.84


# Dogfood run 2 as recorded: each ticket's coverage rejections, then the total it merged at.
RUN_2: dict[str, tuple[list[float], float]] = {
    "T01": ([], 100),
    "T02": ([90.91, 99.49, 99.49], 100),
    "T03": ([96.5, 96.5], 99.65),
    "T04": ([98.82, 99.12, 99.12], 99.41),
    "T05": ([98.55], 99.27),
    "T06": ([], 98.84),
    "T07": ([], 98.84),
    "T08": ([], 98.84),
    "T09": ([], 98.84),
    "T10": ([], 99.04),
    "T11": ([], 99.04),
}


@pytest.mark.parametrize(("window", "refused"), [(DEFAULT_WINDOW, []), (5, ["T06", "T07"])])
def test_dogfood_run_2_replayed(
    tmp_path: Path, log: RunLog, window: int, refused: list[str]
) -> None:
    """The default refuses no ticket that merged, and four of the nine rejections pass. Five
    would refuse T06 and T07, because T02 merged at 100% too."""
    passing, merged_but_refused = [], []
    for ticket, (rejected, total) in RUN_2.items():
        for attempt in rejected:
            if measure(tmp_path, log, attempt, window).state == "passed":
                passing.append((ticket, attempt))
        if measure(tmp_path, log, total, window).state == "failed":
            merged_but_refused.append(ticket)
        merge(log, total, ticket, window)
    assert passing == [("T02", 99.49), ("T02", 99.49), ("T04", 99.12), ("T04", 99.12)]
    assert merged_but_refused == refused


def test_coverage_loses_at_most_the_tolerance_per_window(tmp_path: Path, log: RunLog) -> None:
    """Every ticket lands at the lowest total that passes."""
    merge(log, 99.4)
    landed = []
    for number in range(2, 12):
        lowest = measure(tmp_path, log, 99).lowest
        landed.append(lowest)
        merge(log, lowest, f"T{number:02}")
    assert landed == [98.4] * 5 + [97.4] * 5


def test_a_merge_recorded_twice_counts_once(log: RunLog) -> None:
    """Recovery after a crash repeats ``finish``."""
    merge(log, 99.4)
    merge(log, 98.8, "T02")
    run = log.list_runs()[0]
    record_merge(log, run.id, "T02", {"commit": "abc"}, 5)
    assert coverage_mark(log, 5) == CoverageMark(99.4, 2)


def test_t73s_events_count_with_the_mark_they_raised(log: RunLog) -> None:
    run = log.start_run("T01")
    log.append_event(run.id, EventKind.INTEGRATE, {"commit": "a", "coverage_mark": 99.4})
    log.append_event(run.id, EventKind.INTEGRATE, {"commit": "b"})  # below it: no total kept
    assert coverage_mark(log, 5) == CoverageMark(99.4, 1)


def test_a_reset_lowers_the_mark_and_history_starts_there(tmp_path: Path, log: RunLog) -> None:
    merge(log, 100)
    merge(log, 98.84, "T02")
    assert measure(tmp_path, log, 98.5).state == "failed"
    reset_mark(log, 100, 98.84, "T01 was an empty project")
    assert coverage_mark(log, 5) == CoverageMark(98.84, 1)
    after = measure(tmp_path, log, 98.5)
    assert (after.state, after.mark) == ("passed", 98.84)
    merge(log, 98.5, "T03")
    assert coverage_mark(log, 5) == CoverageMark(98.84, 2)
    reset_mark(log, 98.84, None)
    assert coverage_mark(log, 5) == CoverageMark(None, 0)
    assert measure(tmp_path, log, 90).state == "passed"
    merge(log, 90, "T04")
    assert coverage_mark(log, 5) == CoverageMark(90, 1)


def test_nothing_in_the_worktree_can_set_the_mark(tmp_path: Path, log: RunLog) -> None:
    """The agent plants every file the mark is or was kept in; only the workspace counts."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    merge(log, 99.4)
    with RunLog(worktree, daemon_instance="agent") as planted:
        merge(planted, 10)
    (worktree / "coverage.json").write_text('{"total": 10, "ticket": "T01"}', encoding="utf-8")
    assert _coverage(coverage_ctx(worktree, log, "coverage.xml"), PASSED_TEST).mark == 99.4
    assert log.db_path == state_db_path(log.workspace)
    assert not log.db_path.resolve().is_relative_to(worktree.resolve())


def test_a_project_from_before_the_mark_starts_at_mains_stored_total(log: RunLog) -> None:
    assert mark(log) is None
    stored = log.workspace / "coverage.json"
    stored.write_text('{"total": 99.04, "ticket": "T11"}', encoding="utf-8")
    assert coverage_mark(log, 5) == CoverageMark(99.04, 1)
    assert "coverage_mark" not in merge(log, 98.5)
    assert coverage_mark(log, 5) == CoverageMark(99.04, 2)
    for number in range(2, 6):
        merge(log, 98.5, f"T{number:02}")
    assert mark(log) == 98.5  # it ages out like a merge
    reset_mark(log, 98.5, None)
    assert mark(log) is None  # and doesn't come back after a reset


@pytest.mark.parametrize("content", [None, "not a report", '{"totals": {}}'])
def test_a_missing_or_unreadable_report_fails_once_there_is_a_mark(
    tmp_path: Path, log: RunLog, content: str | None
) -> None:
    if content is not None:
        (tmp_path / "coverage.xml").write_text(content, encoding="utf-8")
    merge(log, 91.2)
    coverage = _coverage(coverage_ctx(tmp_path, log, "coverage.xml"), PASSED_TEST)
    assert (coverage.problem, coverage.mark, coverage.total) == (MISSING, 91.2, None)
    assert coverage.state == "failed"


def test_a_missing_report_fails_with_a_floor_even_before_the_first_mark(
    tmp_path: Path, log: RunLog
) -> None:
    coverage = _coverage(coverage_ctx(tmp_path, log, "coverage.xml", floor=85), PASSED_TEST)
    assert coverage.problem == MISSING


def test_a_missing_report_skips_while_there_is_no_mark(tmp_path: Path, log: RunLog) -> None:
    coverage = _coverage(coverage_ctx(tmp_path, log, "coverage.xml"), PASSED_TEST)
    assert coverage.state == "not_checked"
    assert coverage.note == "Coverage not compared: coverage.xml is missing or unreadable"


def test_no_coverage_report_changes_nothing(tmp_path: Path, log: RunLog) -> None:
    merge(log, 91.2)
    coverage = _coverage(coverage_ctx(tmp_path, log, None), PASSED_TEST)
    assert coverage.state == "not_checked"
    assert coverage.note == "Coverage not compared: no gates.coverage_report in project.yaml"


def test_an_acceptance_gate_that_ran_cases_but_is_not_checked_says_why_in_the_phase() -> None:
    """T96: the app ignored SPOOLHQ_DATA_DIR. Having no cases at all (no log) stays quiet."""
    reason = "not checked: the project does not keep its state under SPOOLHQ_DATA_DIR"
    base = gate_result("acceptance", GateStatus.NOT_CHECKED)
    ran = dataclasses.replace(base, excerpt=f"{reason}\nx", log_path=Path("acceptance.log"))
    none = dataclasses.replace(base, excerpt="not checked: T01 has no cases", log_path=None)
    assert _unchecked_cases(GateRun((ran,))) == reason
    assert _unchecked_cases(GateRun((none,))) is None

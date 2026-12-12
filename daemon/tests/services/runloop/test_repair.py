"""The formatting repair (T71): when the format gate fails first, code runs the project's
declared formatter once per attempt, matched token for token; it costs no attempt and is
never silent."""

import json
from pathlib import Path

import pytest

from spoolhq.services.gates import GateRun, GateStatus
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import RunLoop, repair
from spoolhq.services.runs import EventKind, RunLog, RunRegistry, RunStatus
from tests.conftest import fake_tool_cmd
from tests.services.runloop.conftest import PASSING, LoopFactory, Merging, Transcripts, gate_result

FORMAT_FAILING = GateRun(
    (
        gate_result("install", GateStatus.PASSED),
        gate_result("format", GateStatus.FAILED),
        gate_result("lint", GateStatus.PASSED),
        gate_result("test", GateStatus.PASSED),
    )
)


def declare_format(projects_dir: Path, check: bool = True) -> str:
    """A formatter that changes ``hello.py`` in the worktree (appends a line), with a
    ``format_check`` so the gate didn't run it (``check=False``: ``format`` alone)."""
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.format = fake_tool_cmd("append", "hello.py")
    settings.commands.format_check = fake_tool_cmd("pass") if check else None
    save_project(settings, projects_dir=projects_dir)
    return settings.commands.format


def run(loop: RunLoop, registry: RunRegistry) -> RunLog:
    loop.start("demo", "next")
    loop.wait("demo")
    return registry.get("demo").run_log


def repairs(log: RunLog) -> list[dict[str, object]]:
    return [
        e.payload for e in log.events_since(0, limit=10_000) if e.kind is EventKind.ATTEMPT_REPAIR
    ]


@pytest.mark.integration
def test_a_format_failure_is_repaired_without_spending_an_attempt(
    make_loop: LoopFactory, transcripts: Transcripts, projects_dir: Path, registry: RunRegistry
) -> None:
    command = declare_format(projects_dir)
    merging = Merging()
    loop, gates = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        gates=[FORMAT_FAILING, PASSING],
        integrator=merging,
    )
    log = run(loop, registry)
    attempts = log.list_attempts(1)
    assert log.get_run(1).status is RunStatus.DONE
    assert len(attempts) == 1 and len(gates.calls) == 2
    assert len(loop.agents.implementer.calls) == 1  # type: ignore[attr-defined]
    expected = {"command": command, "status": "passed", "files": ["hello.py"], "gates_passed": True}
    assert attempts[0].repair == expected
    assert attempts[0].failure is None
    assert repairs(log) == [expected]  # in the transcript's events
    transcript = (log.workspace / attempts[0].dir / "transcript.jsonl").read_text(encoding="utf-8")
    assert '"type":"spoolhq_repair"' in transcript
    assert merging.commits["T01"] == ["spool: T01 attempt 1", "spool: T01 attempt 1"]


def test_without_a_format_command_it_costs_an_attempt_and_the_prompt_says_what_to_run(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    loop, _ = make_loop(
        [transcripts.implement(), transcripts.implement()],
        [transcripts.review("approve")],
        gates=[FORMAT_FAILING, PASSING],
    )
    log = run(loop, registry)
    attempts = log.list_attempts(1)
    assert len(attempts) == 2 and attempts[0].repair is None
    assert attempts[0].failure is not None and attempts[0].failure["class"] == "format"
    prompt = str(loop.agents.implementer.calls[1][0])  # type: ignore[attr-defined]
    assert "the project declares no format command. Run `just lint`" in prompt


@pytest.mark.integration
def test_a_repair_that_leaves_gates_failing_rejects_and_happens_once(
    make_loop: LoopFactory, transcripts: Transcripts, projects_dir: Path, registry: RunRegistry
) -> None:
    command = declare_format(projects_dir)
    loop, gates = make_loop(
        [transcripts.implement(), transcripts.implement()],
        [transcripts.review("approve")],
        gates=[FORMAT_FAILING, FORMAT_FAILING, PASSING],
    )
    log = run(loop, registry)
    first, second = log.list_attempts(1)
    assert len(gates.calls) == 3  # one repair: gates, repair, gates; then attempt 2
    assert first.repair is not None and first.repair["gates_passed"] is False
    assert first.failure is not None and first.failure["class"] == "format"
    assert second.repair is None
    prompt = str(loop.agents.implementer.calls[1][0])  # type: ignore[attr-defined]
    assert f"Run `{command}` to fix it" in prompt


@pytest.mark.integration
def test_a_repair_between_two_identical_failures_does_not_reset_the_history(
    make_loop: LoopFactory, transcripts: Transcripts, projects_dir: Path, registry: RunRegistry
) -> None:
    declare_format(projects_dir)
    loop, _ = make_loop([transcripts.implement() for _ in range(4)], gates=[FORMAT_FAILING])
    log = run(loop, registry)
    reason = log.get_run(1).reason
    assert reason == "no progress: attempts 1 and 2 failed the same way, format (format)"
    assert [a.repair is not None for a in log.list_attempts(1)] == [True, True]


def test_a_refused_repair_is_recorded_and_runs_nothing(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[object] = []
    monkeypatch.setattr(repair, "exact_command", lambda *_: "refused for the test")
    monkeypatch.setattr(repair, "try_command", lambda *args: ran.append(args))
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.format = "fmt"
    save_project(settings, projects_dir=projects_dir)
    loop, _ = make_loop(
        [transcripts.implement(), transcripts.implement()],
        [transcripts.review("approve")],
        gates=[FORMAT_FAILING, PASSING],
    )
    log = run(loop, registry)
    first = log.list_attempts(1)[0]
    assert ran == []
    assert first.repair == {
        "command": "fmt",
        "status": "refused",
        "refused": "refused for the test",
        "gates_passed": False,
    }
    assert json.dumps(first.repair)  # stored as JSON


class FormatGateRan:
    """Gates without ``format_check``: the format gate's own run of ``format`` changed
    ``hello.py`` and failed; after the repair's commit they pass."""

    def __init__(self) -> None:
        self.calls: list[Path] = []

    def __call__(self, worktree: Path, *args: object, **kwargs: object) -> GateRun:
        self.calls.append(worktree)
        if len(self.calls) == 1:
            with (worktree / "hello.py").open("a", encoding="utf-8") as file:
                file.write("formatted\n")
            return FORMAT_FAILING
        return PASSING


@pytest.mark.integration
def test_without_format_check_the_gates_run_of_format_is_the_repair(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    projects_dir: Path,
    registry: RunRegistry,
    tmp_path: Path,
) -> None:
    marker = tmp_path / "formatter-ran"
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.format = command = fake_tool_cmd("marker", marker.as_posix())
    save_project(settings, projects_dir=projects_dir)
    merging = Merging()
    loop, _ = make_loop(
        [transcripts.implement()], [transcripts.review("approve")], integrator=merging
    )
    gates = FormatGateRan()
    loop.gates = gates  # type: ignore[assignment]
    log = run(loop, registry)
    (attempt,) = log.list_attempts(1)
    assert log.get_run(1).status is RunStatus.DONE and len(gates.calls) == 2
    expected = {"command": command, "status": "passed", "files": ["hello.py"], "gates_passed": True}
    assert attempt.repair == expected
    assert not marker.exists()  # the gate's run was the repair: no second run on top
    assert merging.commits["T01"] == ["spool: T01 attempt 1", "spool: T01 attempt 1"]

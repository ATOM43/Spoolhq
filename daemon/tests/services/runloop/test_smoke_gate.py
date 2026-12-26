"""The smoke gate through whole runs, with the real ``run_gates``: where it runs, and
that a project without a smoke command still reaches the reviewer."""

from pathlib import Path

import pytest

from spoolhq.services.gates import run_gates
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import LocalIntegrator
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.conftest import fake_tool_cmd
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_notes_files import outcome, run
from tests.services.runloop.test_quality import gates_json

pytestmark = pytest.mark.integration


def set_commands(projects_dir: Path, **commands: str) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    for name, command in commands.items():
        setattr(settings.commands, name, command)
    save_project(settings, projects_dir=projects_dir)


def results(registry: RunRegistry) -> list[dict[str, object]]:
    return list(gates_json(registry)["results"])  # type: ignore[call-overload]


def run_once(make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock) -> int:
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    loop.gates = run_gates
    run(loop)
    return len(loop.agents.reviewer.calls)  # type: ignore[attr-defined]


def test_smoke_runs_after_test_and_before_the_built_in_gates(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
) -> None:
    passing = fake_tool_cmd("pass")
    set_commands(
        projects_dir,
        lint=passing,
        test=passing,
        format=passing,
        smoke=passing,
        start=passing,
    )
    run_once(make_loop, transcripts, clock)
    assert outcome(registry)[0] is RunStatus.DONE
    names = [r["name"] for r in results(registry)]
    assert names == [
        "install",
        "format",
        "lint",
        "test",
        "smoke",
        "ui_shell",
        "acceptance",
        "file_size",
        "test_guard",
        "secret_scan",
    ]
    assert results(registry)[4]["status"] == "passed"


def test_no_smoke_command_is_recorded_not_checked_and_the_attempt_is_reviewed(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
) -> None:
    set_commands(projects_dir, lint=fake_tool_cmd("pass"), test=fake_tool_cmd("pass"))
    reviews = run_once(make_loop, transcripts, clock)
    status, _, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.DONE, [("initial", "approved")])
    assert reviews == 1
    smoke = {r["name"]: r for r in results(registry)}["smoke"]
    assert smoke["status"] == "not_checked"


def test_a_disabled_smoke_gate_is_recorded_skipped(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
    tmp_path: Path,
) -> None:
    marker = tmp_path / "smoke-ran"
    set_commands(
        projects_dir,
        lint=fake_tool_cmd("pass"),
        test=fake_tool_cmd("pass"),
        smoke=fake_tool_cmd("marker", marker.as_posix()),
    )
    settings = load_project("demo", projects_dir=projects_dir)
    settings.gates.smoke.enabled = False
    save_project(settings, projects_dir=projects_dir)
    run_once(make_loop, transcripts, clock)
    smoke = {r["name"]: r for r in results(registry)}["smoke"]
    assert smoke["status"] == "skipped"
    assert not marker.exists()

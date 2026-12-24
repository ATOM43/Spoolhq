"""The smoke gate: its four outcomes, its timeout and its process group."""

import os
import socket
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from spoolhq.services.gates import (
    DEFAULT_TIMEOUTS,
    GateResult,
    GateRun,
    GateStatus,
    check_start,
    run_gates,
    runner,
)
from tests.conftest import UNSANDBOXED, fake_tool_cmd
from tests.services.gates.test_process import alive

pytestmark = pytest.mark.integration

PASS = fake_tool_cmd("pass")


def smoke_run(
    tmp_path: Path, smoke: str | None, *, timeout_s: float = 300, enabled: bool = True
) -> GateRun:
    worktree = tmp_path / "wt"
    worktree.mkdir(exist_ok=True)
    commands = {"install": PASS, "lint": PASS, "test": PASS, "smoke": smoke}
    return run_gates(
        worktree,
        commands,
        {**DEFAULT_TIMEOUTS, "smoke": timeout_s},
        tmp_path / "logs",
        smoke_enabled=enabled,
        sandbox=UNSANDBOXED,
    )


def smoke_of(run: GateRun) -> GateResult:
    return next(result for result in run.results if result.name == "smoke")


def test_a_passing_smoke_command_passes_with_a_duration(tmp_path: Path) -> None:
    run = smoke_run(tmp_path, PASS)
    smoke = smoke_of(run)
    assert [r.name for r in run.results] == ["install", "format", "lint", "test", "smoke"]
    assert (smoke.status, smoke.exit_code) == (GateStatus.PASSED, 0)
    assert smoke.duration_s > 0
    assert run.passed


def test_a_failing_smoke_command_keeps_its_first_failure(tmp_path: Path) -> None:
    run = smoke_run(tmp_path, fake_tool_cmd("long-fail"))
    smoke = smoke_of(run)
    assert (smoke.status, smoke.exit_code) == (GateStatus.FAILED, 1)
    assert "ERROR smoke: /api/items returned 500" in smoke.excerpt
    assert smoke.excerpt_trimmed
    assert smoke.output_lines == 2_000
    assert not run.passed
    assert run.first_failure is smoke


def test_no_smoke_command_is_not_checked_and_not_a_pass(tmp_path: Path) -> None:
    run = smoke_run(tmp_path, None)
    smoke = smoke_of(run)
    assert smoke.status is GateStatus.NOT_CHECKED
    assert smoke.status.value == "not_checked"
    assert smoke.log_path is None
    assert "no commands.smoke" in smoke.excerpt
    # It doesn't fail the run, and it isn't counted as a failure either.
    assert run.passed
    assert run.first_failure is None
    assert run.failed_commands == ""


def test_a_disabled_smoke_gate_is_skipped_and_never_runs(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    run = smoke_run(tmp_path, fake_tool_cmd("marker", marker.as_posix()), enabled=False)
    smoke = smoke_of(run)
    assert smoke.status is GateStatus.SKIPPED
    assert "gates.smoke.enabled is false" in smoke.excerpt
    assert not marker.exists()
    assert run.passed


def test_a_smoke_timeout_fails_naming_the_command_and_limit(tmp_path: Path) -> None:
    command = fake_tool_cmd("sleep")
    start = time.monotonic()
    run = smoke_run(tmp_path, command, timeout_s=1)
    assert time.monotonic() - start < 3
    smoke = smoke_of(run)
    assert smoke.status is GateStatus.FAILED
    assert smoke.exit_code is None
    assert smoke.excerpt.startswith(f"gate 'smoke': `{command}` timed out after its 1 s limit")
    assert not run.passed


def group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@pytest.mark.skipif(sys.platform == "win32", reason="process groups are POSIX only")
def test_no_process_of_the_smoke_group_outlives_the_gate(tmp_path: Path) -> None:
    pids = tmp_path / "pids"
    run = smoke_run(tmp_path, fake_tool_cmd("orphan", pids.as_posix()), timeout_s=1)
    parent, child = (int(pid) for pid in pids.read_text(encoding="utf-8").split())
    deadline = time.monotonic() + 5
    while (alive(child) or group_alive(parent)) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not alive(parent)
    assert not alive(child)
    assert not group_alive(parent)  # the gate's process group id is the parent's pid
    assert smoke_of(run).status in (GateStatus.PASSED, GateStatus.FAILED)


def test_check_start_accepts_a_command_that_keeps_running(tmp_path: Path) -> None:
    pids = tmp_path / "child.pid"
    assert (
        check_start(
            fake_tool_cmd("sleep-with-child", pids.as_posix()), tmp_path, 1.0, sandbox=UNSANDBOXED
        )
        is None
    )
    child = int(pids.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 5
    while alive(child) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not alive(child)


def test_check_start_rejects_a_command_that_exits(tmp_path: Path) -> None:
    problem = check_start(fake_tool_cmd("exit-soon"), tmp_path, 3.0, sandbox=UNSANDBOXED)
    assert problem is not None
    assert problem.startswith("exited after ")
    assert problem.endswith("s; it must keep running")


def test_check_start_names_a_missing_program_or_a_bad_command(tmp_path: Path) -> None:
    assert check_start("no-such-program-xyz", tmp_path, sandbox=UNSANDBOXED) == (
        "program 'no-such-program-xyz' not found on PATH"
    )
    assert check_start('run "x', tmp_path, sandbox=UNSANDBOXED) is not None


@pytest.fixture
def taken_port() -> Iterator[int]:
    """A port another program is listening on, standing in for 8000, the fastapi-react
    `start` default. Ephemeral, so no other test or xdist worker can free or take it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        yield sock.getsockname()[1]


def test_check_start_passes_a_free_port_so_a_taken_default_does_not_matter(
    tmp_path: Path, taken_port: int
) -> None:
    # `bind` serves on its last argument: the taken port, unless check_start appends one.
    assert (
        check_start(fake_tool_cmd("bind", str(taken_port)), tmp_path, 1.0, sandbox=UNSANDBOXED)
        is None
    )


def test_check_start_blames_a_taken_port_not_the_command(
    tmp_path: Path, taken_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The free port it picked was taken before the command bound it.
    monkeypatch.setattr(runner, "free_port", lambda port=0: taken_port if port == 0 else 0)
    problem = check_start(fake_tool_cmd("bind"), tmp_path, 3.0, sandbox=UNSANDBOXED)
    assert problem == (
        f"couldn't be checked: port {taken_port} was taken by another program; try again"
    )

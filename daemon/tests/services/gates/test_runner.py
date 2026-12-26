"""``run_gates`` and ``check_done_when`` end to end with ``fake_tool.py``."""

import dataclasses
import sys
import threading
import time
from pathlib import Path

import pytest

from spoolhq.services.gates import (
    DEFAULT_TIMEOUTS,
    GATE_ORDER,
    GateCheck,
    GateResult,
    GateRun,
    GateStatus,
    check_done_when,
    gate_checked,
    run_gates,
    try_command,
)
from spoolhq.services.gates.model import GateName
from spoolhq.services.gates.output import EXCERPT_CHARS
from spoolhq.services.gates.runner import FORMAT_WRITES_NOTE, NO_FORMAT_NOTE
from spoolhq.services.git import status_entries
from tests.conftest import UNSANDBOXED, fake_tool_cmd

pytestmark = pytest.mark.integration

PASS = fake_tool_cmd("pass")


def gates(tmp_path: Path, *, install: str = PASS, lint: str = PASS, test: str = PASS) -> GateRun:
    worktree = tmp_path / "wt"
    worktree.mkdir(exist_ok=True)
    return run_gates(
        worktree,
        {"install": install, "lint": lint, "test": test},
        DEFAULT_TIMEOUTS,
        tmp_path / "logs",
        log_root=tmp_path,
        sandbox=UNSANDBOXED,
    )


def test_all_passing(tmp_path: Path) -> None:
    run = gates(tmp_path)

    assert run.passed
    assert run.first_failure is None
    assert [r.status for r in run.results] == [
        GateStatus.PASSED,
        GateStatus.SKIPPED,  # no format command
        GateStatus.PASSED,
        GateStatus.PASSED,
        GateStatus.NOT_CHECKED,
    ]
    assert run.results[3].log_path == tmp_path / "logs" / "test.log"
    assert run.results[3].output_lines == 1
    assert run.to_gate_failures() == ()


def test_failing_test(tmp_path: Path) -> None:
    result = gates(tmp_path, test=fake_tool_cmd("fail-test")).results[3]

    assert result.status is GateStatus.FAILED
    assert result.exit_code == 1
    assert result.failing_tests == ("tests/test_math.py::test_add", "tests/test_math.py::test_sub")
    assert "FAILED tests/test_math.py::test_add - assert 2 == 3" in result.excerpt


def test_lint_error(tmp_path: Path) -> None:
    run = gates(tmp_path, lint=fake_tool_cmd("lint-error"))
    result = run.results[2]

    assert result.status is GateStatus.FAILED
    assert "src/app.py:3:1: error: Name 'x' is not defined  [name-defined]" in result.excerpt
    assert result.failing_tests == ()
    assert run.first_failure is result


def test_timeout(tmp_path: Path) -> None:
    start = time.monotonic()
    run = run_gates(
        tmp_path,
        {"install": PASS, "lint": PASS, "test": fake_tool_cmd("sleep")},
        {**DEFAULT_TIMEOUTS, "test": 1},
        tmp_path / "logs",
        sandbox=UNSANDBOXED,
    )  # no log_root: the footer names the full path
    result = run.results[3]
    footer = f"[full log: {(tmp_path / 'logs' / 'test.log').as_posix()}]"

    assert time.monotonic() - start < 10
    assert result.status is GateStatus.TIMED_OUT
    assert result.exit_code is None
    assert run.to_gate_failures() == (
        {
            "command": result.command,
            "exit_code": None,
            "timed_out": True,
            "output_excerpt": f"sleeping\n{footer}",
        },
    )


def test_fifty_thousand_lines_keep_the_first_failure(tmp_path: Path) -> None:
    result = gates(tmp_path, test=fake_tool_cmd("flood")).results[3]

    assert result.status is GateStatus.FAILED
    assert result.output_lines == 50_002
    assert result.output_truncated is False
    assert len(result.excerpt) <= EXCERPT_CHARS
    assert "FAILED tests/test_big.py::test_first - assert 1 == 2" in result.excerpt
    assert "lines cut …]" in result.excerpt
    assert result.excerpt.endswith("2 failed, 49998 passed\n[full log: logs/test.log]")
    assert result.failing_tests == (
        "tests/test_big.py::test_first",
        "tests/test_big.py::test_second",
    )
    assert result.log_path is not None
    log_lines = result.log_path.read_text(encoding="utf-8").split("\n")
    assert len(log_lines) == 50_003 and log_lines[-1] == ""


def test_failing_install_skips_lint_and_test(tmp_path: Path) -> None:
    run = gates(tmp_path, install=fake_tool_cmd("fail-test"))

    assert [r.status for r in run.results] == [
        GateStatus.FAILED,
        GateStatus.SKIPPED,
        GateStatus.SKIPPED,
        GateStatus.SKIPPED,
        GateStatus.NOT_CHECKED,
    ]
    assert run.results[2].log_path is None


def test_failing_lint_still_runs_test(tmp_path: Path) -> None:
    run = gates(tmp_path, lint=fake_tool_cmd("lint-error"), test=fake_tool_cmd("fail-test"))

    assert [r.status for r in run.results] == [
        GateStatus.PASSED,
        GateStatus.SKIPPED,
        GateStatus.FAILED,
        GateStatus.FAILED,
        GateStatus.NOT_CHECKED,
    ]
    assert [f["command"] for f in run.to_gate_failures()] == [
        run.results[2].command,
        run.results[3].command,
    ]


def test_secrets_never_reach_a_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "GITHUB_TOKEN", "MY_SECRET", "CLICKUP_API_KEY"):
        monkeypatch.setenv(name, "secret-value")

    result = gates(tmp_path, test=fake_tool_cmd("print-env")).results[3]

    assert result.log_path is not None
    env = result.log_path.read_text(encoding="utf-8")
    assert "secret-value" not in env
    lines = env.splitlines()
    assert "CI=1" in lines
    assert "NO_COLOR=1" in lines


def test_missing_program_is_an_error(tmp_path: Path) -> None:
    run = gates(tmp_path, test="no-such-program-spoolhq test")
    result = run.results[3]

    assert result.status is GateStatus.ERROR
    assert result.excerpt == "gate 'test': program 'no-such-program-spoolhq' not found on PATH"
    assert result.exit_code is None
    assert result.log_path is None
    assert not run.passed
    assert run.first_failure is result
    assert run.to_gate_failures() == ()


def test_shell_syntax_is_an_error_even_unvalidated(tmp_path: Path) -> None:
    result = gates(tmp_path, test="just test && rm -rf /").results[3]

    assert result.status is GateStatus.ERROR
    assert result.excerpt == (
        "gate 'test': shell syntax isn't supported; put it in a justfile recipe"
    )


def test_ansi_and_invalid_utf8_in_the_excerpt(tmp_path: Path) -> None:
    result = gates(tmp_path, test=fake_tool_cmd("ansi")).results[3]

    assert result.excerpt == (
        "FAILED tests/a.py::test_red - boom\nbad � byte\ndone\n[full log: logs/test.log]"
    )
    assert result.excerpt_trimmed is False
    assert result.failing_tests == ("tests/a.py::test_red",)


def test_same_worktree_gives_equal_results(tmp_path: Path) -> None:
    def without_duration(run: GateRun) -> list[GateResult]:
        return [dataclasses.replace(r, duration_s=0.0) for r in run.results]

    first = gates(tmp_path, test=fake_tool_cmd("fail-test"))
    second = gates(tmp_path, test=fake_tool_cmd("fail-test"))

    assert without_duration(first) == without_duration(second)


def test_done_when_maps_configured_commands_only(tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    test_cmd = fake_tool_cmd("fail-test")
    commands = {"install": PASS, "lint": "just lint", "test": test_cmd}
    run = gates(tmp_path, lint=PASS, test=test_cmd)
    rogue = fake_tool_cmd("marker", str(marker))

    checks = check_done_when(
        [
            f"`{test_cmd}` passes",
            f"`{PASS}` passes on a clean checkout",
            f"`{rogue}` passes",
            "`rm -rf ~` passes",
            "the README mentions `just test`",
            "no command here",
        ],
        commands,
        run,
    )

    assert [(c.command, c.status) for c in checks] == [
        (test_cmd, "failed"),
        (PASS, "passed"),
        (rogue, "not_a_gate"),
        ("rm -rf ~", "not_a_gate"),
    ]
    assert checks[0].item == f"`{test_cmd}` passes"
    assert not marker.exists()


def test_done_when_with_just_test(tmp_path: Path) -> None:
    passing = gates(tmp_path)
    commands = {"install": "just install", "lint": "just lint", "test": "just test"}
    failing = dataclasses.replace(
        passing,
        results=(
            *passing.results[:3],
            dataclasses.replace(passing.results[3], status=GateStatus.FAILED),
        ),
    )

    assert check_done_when(["`just test` passes"], commands, passing)[0].status == "passed"
    assert check_done_when(["`just test` passes"], commands, failing)[0].status == "failed"


def test_try_command_keeps_the_output_of_a_pass_and_no_log(tmp_path: Path) -> None:
    result = try_command("test", PASS, tmp_path, 30, sandbox=UNSANDBOXED)
    assert result.status is GateStatus.PASSED
    assert "3 passed" in result.excerpt
    assert result.log_path is None


def test_try_command_reports_a_failure_and_a_timeout(tmp_path: Path) -> None:
    failed = try_command("test", fake_tool_cmd("fail-test"), tmp_path, 30, sandbox=UNSANDBOXED)
    assert failed.status is GateStatus.FAILED
    assert failed.failing_tests == ("tests/test_math.py::test_add", "tests/test_math.py::test_sub")
    timed_out = try_command("lint", fake_tool_cmd("sleep"), tmp_path, 0.5, sandbox=UNSANDBOXED)
    assert (timed_out.status, timed_out.exit_code) == (GateStatus.TIMED_OUT, None)


def test_an_unset_command_is_skipped_and_the_run_still_passes(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    run = run_gates(
        worktree,
        {"install": None, "test": PASS},
        DEFAULT_TIMEOUTS,
        tmp_path / "l",
        sandbox=UNSANDBOXED,
    )
    assert [r.status for r in run.results] == [
        GateStatus.SKIPPED,
        GateStatus.SKIPPED,
        GateStatus.SKIPPED,
        GateStatus.PASSED,
        GateStatus.NOT_CHECKED,
    ]
    assert run.passed


def test_try_command_stops_when_cancelled(tmp_path: Path) -> None:
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    started = time.monotonic()
    result = try_command("test", fake_tool_cmd("sleep"), tmp_path, 60, cancel, sandbox=UNSANDBOXED)
    assert result.status is GateStatus.TIMED_OUT
    assert time.monotonic() - started < 20


def test_a_secret_in_gate_output_is_redacted(tmp_path: Path) -> None:
    key = "sk-ant-" + "api03-Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2"
    result = gates(tmp_path, test=fake_tool_cmd("echo-fail", key)).results[3]
    assert result.status is GateStatus.FAILED
    assert "[redacted: Anthropic key]" in result.excerpt
    assert key not in result.excerpt
    assert key not in (tmp_path / "logs" / "test.log").read_text(encoding="utf-8")


# --- a program named by its path in the worktree ------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="runs a #! script; Windows has its own test")
def test_a_relative_program_runs_from_the_worktree(tmp_path: Path) -> None:
    script = tmp_path / "wt" / "scripts" / "lint.sh"
    script.parent.mkdir(parents=True)
    script.write_text("#!/bin/sh\necho ran\n", encoding="utf-8")
    script.chmod(0o755)
    result = gates(tmp_path, lint="./scripts/lint.sh").results[2]
    assert result.status is GateStatus.PASSED, result.excerpt


@pytest.mark.skipif(sys.platform != "win32", reason="runs .cmd and .ps1 scripts")
def test_a_windows_backslash_path_runs_from_the_worktree(tmp_path: Path) -> None:
    scripts = tmp_path / "wt" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "fmt.cmd").write_text("@echo ran\n", encoding="utf-8")
    (scripts / "fmt.ps1").write_text("Write-Output ran\n", encoding="utf-8")
    powershell = r"powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\fmt.ps1"
    for command in (r".\scripts\fmt.cmd", "./scripts/fmt.cmd", powershell):
        result = gates(tmp_path, lint=command).results[2]
        assert result.status is GateStatus.PASSED, (command, result.excerpt)
    # Windows can't start a .ps1 itself (not in PATHEXT): it needs powershell -File.
    result = gates(tmp_path, lint=r".\scripts\fmt.ps1").results[2]
    assert result.status is GateStatus.ERROR


# --- the format gate ---------------------------------------------------------------------


def format_gate(worktree: Path, logs: Path, *, in_loop: bool = True, **commands: str) -> GateResult:
    """``in_loop``: called as the run loop does, with ``git status``."""
    run = run_gates(
        worktree,
        {"install": PASS, "lint": PASS, "test": PASS, **commands},
        DEFAULT_TIMEOUTS,
        logs,
        status=status_entries if in_loop else None,
        sandbox=UNSANDBOXED,
    )
    assert [r.name for r in run.results] == list(GATE_ORDER)
    return run.results[1]


def test_the_format_gate_runs_after_install_and_before_lint() -> None:
    assert GATE_ORDER.index("format") == GATE_ORDER.index("install") + 1
    assert GATE_ORDER.index("format") + 1 == GATE_ORDER.index("lint")


def test_format_check_decides_by_its_exit_code(tmp_path: Path) -> None:
    failed = format_gate(tmp_path, tmp_path / "l", format_check=fake_tool_cmd("echo-fail", "x"))
    assert failed.status is GateStatus.FAILED and failed.exit_code == 1
    passed = format_gate(tmp_path, tmp_path / "l", format_check=PASS, format="unused")
    assert passed.status is GateStatus.PASSED and passed.command == PASS


def test_format_alone_fails_when_it_changes_the_worktree(git_repo: Path, tmp_path: Path) -> None:
    changing = fake_tool_cmd("append", "hello.py")
    result = format_gate(git_repo, tmp_path / "l", format=changing)
    assert (result.status, result.command) == (GateStatus.FAILED, changing)
    assert "changed 1 files: ?? hello.py" in result.excerpt
    assert (git_repo / "hello.py").read_text(encoding="utf-8") == "ran\n"  # left to commit


def test_format_alone_never_runs_outside_the_run_loop(git_repo: Path, tmp_path: Path) -> None:
    changing = fake_tool_cmd("append", "hello.py")
    result = format_gate(git_repo, tmp_path / "l", in_loop=False, format=changing)
    assert (result.status, result.command) == (GateStatus.SKIPPED, changing)
    assert result.excerpt == FORMAT_WRITES_NOTE
    assert status_entries(git_repo) == []


@pytest.mark.parametrize("mode", ["pass", "fail-test"])
def test_format_check_is_the_same_in_and_outside_the_run_loop(
    git_repo: Path, tmp_path: Path, mode: str
) -> None:
    commands = {"format_check": fake_tool_cmd(mode), "format": fake_tool_cmd("append", "x.py")}
    inside, outside = (
        dataclasses.replace(
            format_gate(git_repo, tmp_path / "l", in_loop=in_loop, **commands), duration_s=0
        )
        for in_loop in (True, False)
    )
    assert inside == outside
    assert inside.status is (GateStatus.PASSED if mode == "pass" else GateStatus.FAILED)
    assert status_entries(git_repo) == []


def test_format_alone_passes_when_nothing_changes(git_repo: Path, tmp_path: Path) -> None:
    assert format_gate(git_repo, tmp_path / "l", format=PASS).status is GateStatus.PASSED


def test_format_alone_without_git_is_an_error_not_a_pass(tmp_path: Path) -> None:
    result = format_gate(tmp_path, tmp_path / "l", format=PASS)  # not a repository
    assert result.status is GateStatus.ERROR and "git status failed" in result.excerpt


def test_no_format_command_is_skipped_with_its_reason(tmp_path: Path) -> None:
    result = format_gate(tmp_path, tmp_path / "l")
    assert result.status is GateStatus.SKIPPED
    assert result.excerpt == NO_FORMAT_NOTE


def test_a_format_command_with_shell_syntax_never_runs(tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    rogue = fake_tool_cmd("marker", str(marker)) + " && echo"
    result = format_gate(tmp_path, tmp_path / "l", format_check=rogue)
    assert result.status is GateStatus.ERROR and not marker.exists()


def test_done_when_naming_format_check_reads_the_format_gate(tmp_path: Path) -> None:
    commands = {"install": PASS, "format_check": "just fmt-check", "lint": PASS, "test": PASS}
    run = run_gates(
        tmp_path,
        {**commands, "format_check": PASS},
        DEFAULT_TIMEOUTS,
        tmp_path / "l",
        sandbox=UNSANDBOXED,
    )
    assert run.results[1].status is GateStatus.PASSED
    assert check_done_when(["`just fmt-check` passes"], commands, run)[0].status == "passed"


def _result(name: GateName, status: GateStatus) -> GateResult:
    return GateResult(name, f"just {name}", status, 0, 0.0, "", (), 0, False, None)


def test_gate_checked_maps_commands_then_declared_gates() -> None:
    run = GateRun(
        (
            _result("test", GateStatus.PASSED),
            _result("smoke", GateStatus.FAILED),
            _result("secret_scan", GateStatus.PASSED),
        )
    )
    commands = {"test": "just test", "smoke": "just smoke"}
    items = [
        ("`just test` passes", None),  # names a command: T72's path, as before
        ("No secret is committed", "gate:secret_scan"),
        ("The app starts and answers /health", "gate:smoke"),
        ("GET /api/x returns 200", "diff"),
        ("An older item", None),
        ("Never run", "gate:$(touch pwned)"),  # only looked up, never run
    ]

    assert gate_checked(items, commands, run) == {
        1: GateCheck(True, "`just test`"),
        2: GateCheck(True, "secret_scan", partial=True),  # nothing says how much it proves
        3: GateCheck(False, "smoke"),
        6: GateCheck(False, "$(touch pwned)"),
    }


def test_a_command_that_fails_has_a_detail_of_its_full_output(tmp_path: Path) -> None:
    runs = [gates(tmp_path, test=fake_tool_cmd(tool)) for tool in ("flood", "flood", "fail-test")]
    first, second, other = (run.results[3].detail for run in runs)
    assert first and first == second != other
    assert runs[0].results[1].detail == ""  # passed

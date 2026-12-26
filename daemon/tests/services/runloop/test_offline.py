"""The warning that the agent couldn't run the project's checks (T128)."""

from pathlib import Path

import pytest

from spoolhq.services.runloop.commands import agent_commands
from spoolhq.services.runloop.offline import missing_package, runs_command
from spoolhq.services.runs import EventKind, RunRegistry
from tests.services.runloop.test_commands import attempt_of, codex_command, record_codex

CARGO = "error: no matching package named `itoa` found\nlocation searched: crates.io index"
CARGO_TEST = (
    "running 1 test\ntest net::offline ... FAILED\n\nfailures:\n\n---- net::offline stdout ----\n"
    "Could not resolve host: example.com\n\nfailures:\n    net::offline\n\n"
    "test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out\n"
)
WARNING = "The agent couldn't run just test: its packages weren't available offline"
CHECKS = ("just lint", "just test")


@pytest.mark.parametrize(
    "line",
    [
        "error: no matching package named `itoa` found",
        "error: failed to download `itoa v1.0.14`",
        "  [6] Couldn't resolve host name (Could not resolve host: index.crates.io)",
        "As a reminder, you're using offline mode (--offline) which can sometimes cause this",
        "  ╰─▶ Network connectivity is disabled, but the requested data wasn't found in the cache",
        " ERR_PNPM_NO_OFFLINE_TARBALL  A package is missing from the store",
    ],
)
def test_each_known_shape_is_found_and_only_its_line_is_kept(line: str) -> None:
    assert missing_package(f"Compiling app\n{line}\nmore") == " ".join(line.split())
    assert len(missing_package(line + "x" * 5_000) or "") == 300


def test_a_failing_test_or_quoted_source_is_not_a_missing_package() -> None:
    assert missing_package(CARGO_TEST) is None
    assert missing_package('error: unused\n12 |     Err("failed to download")\n') is None
    assert missing_package("error[E0308]: mismatched types") is None


def test_the_command_is_found_inside_a_shell_and_not_by_its_beginning() -> None:
    assert runs_command("/bin/bash -lc 'just test'", "just test")
    assert runs_command("just test -q", "just test")
    assert not runs_command("just test-unit", "just test")
    assert not runs_command("pnpm test:unit", "pnpm test")


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([("just test", CARGO, 101), ("bash -lc 'just test'", CARGO, 101)], [WARNING]),
        # The line is far past the 200 lines a stored result keeps.
        ([("just test", "ok\n" * 500 + CARGO, 101)], [WARNING]),
        ([("just test", CARGO, 101), ("just test", "ok", 0)], []),
        ([("just test", CARGO, 101), ("just test", CARGO_TEST, 101)], []),
        ([("just test", CARGO_TEST, 101)], []),
        ([("cargo build", CARGO, 101)], []),
        # Each command is judged by its own runs.
        ([("just lint", "", 0), ("just test", CARGO, 101)], [WARNING]),
        ([], []),
    ],
)
def test_the_warning_needs_every_run_of_a_check_to_have_failed_that_way(
    registry: RunRegistry, tmp_path: Path, runs: list[tuple[str, str, int]], expected: list[str]
) -> None:
    log, attempt = attempt_of(registry)
    lines = [codex_command(f"c{i}", *run) for i, run in enumerate(runs)]
    record_codex(log, attempt, tmp_path, *lines)

    assert agent_commands(log, attempt, CHECKS).get("warnings", []) == expected
    assert "warnings" not in agent_commands(log, attempt)


def test_the_stored_line_is_redacted(registry: RunRegistry, tmp_path: Path) -> None:
    log, attempt = attempt_of(registry)
    secret = "ghp_" + "a1B2" * 9
    output = f"error: failed to download from `https://{secret}@example.com/x`"
    record_codex(log, attempt, tmp_path, codex_command("c1", "just test", output, 101))
    events = log.events_since(0, run_id=attempt.run_id, limit=100)
    [result] = [e.payload for e in events if e.kind is EventKind.AGENT_TOOL_RESULT]
    assert "failed to download" in result["missing_package"]
    assert secret not in str(result)

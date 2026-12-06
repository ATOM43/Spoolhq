"""`spool endpoints` and `spool endpoints test <name>` (T78)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import endpoints as endpoints_cli
from spoolhq.cli.main import app
from spoolhq.services.endpoints import (
    EndpointFields,
    LastTest,
    ProbeResult,
    add_endpoint,
    get_endpoint,
)

runner = CliRunner()
KEY = "sk-cli-endpoint-key-0123456789"  # noqa: S105 - a fake value the tests look for


def outcome(tools: bool) -> LastTest:
    return LastTest(
        at=datetime(2026, 12, 6, 9, 30, tzinfo=UTC),
        reachable=ProbeResult(passed=True, message="reachable; it lists 1 models"),
        calls_tools=ProbeResult(passed=tools, message="tool probe said so"),
        models=["qwen3"],
    )


def test_no_endpoints_says_where_to_add_one() -> None:
    result = runner.invoke(app, ["endpoints"])
    assert result.exit_code == 0
    assert "No endpoints defined" in result.output


@pytest.mark.parametrize("tools", [True, False])
def test_test_runs_both_probes_keeps_the_result_and_lists_it(
    home: Path, monkeypatch: pytest.MonkeyPatch, tools: bool
) -> None:
    home.mkdir()
    add_endpoint(
        home,
        EndpointFields(name="local", base_url="http://localhost:11434/v1", label="Ollama"),
        KEY,
    )
    seen: list[str | None] = []

    def fake_probe(fields: EndpointFields, key: str | None, model: str | None) -> LastTest:
        seen.append(key)
        return outcome(tools)

    monkeypatch.setattr(endpoints_cli, "probe_endpoint", fake_probe)
    result = runner.invoke(app, ["endpoints", "test", "local"])
    assert result.exit_code == (0 if tools else 1)
    assert seen == [KEY] and KEY not in result.output
    assert "Reachable    passed  reachable; it lists 1 models" in result.output
    assert f"Calls tools  {'passed' if tools else 'failed'}" in result.output
    assert "Models       qwen3" in result.output
    assert get_endpoint(home, "local").last_test == outcome(tools)
    listed = runner.invoke(app, ["endpoints"]).output
    assert "local (Ollama)" in listed and "wire api   responses" in listed
    word = "passed" if tools else "failed"
    assert f"2026-12-06 09:30 UTC · reachable passed · calls tools {word}" in listed


def test_an_unknown_endpoint_and_a_broken_file_fail(home: Path) -> None:
    result = runner.invoke(app, ["endpoints", "test", "nope"])
    assert result.exit_code == 1 and "no endpoint named 'nope'" in result.output
    (home / "endpoints.yaml").write_text("endpoints: 3\n", encoding="utf-8")
    assert runner.invoke(app, ["endpoints"]).exit_code == 1


def test_a_never_tested_endpoint_says_so(home: Path) -> None:
    home.mkdir()
    add_endpoint(home, EndpointFields(name="x", base_url="https://h.example.com/v1"), None)
    assert "last test  never" in runner.invoke(app, ["endpoints"]).output

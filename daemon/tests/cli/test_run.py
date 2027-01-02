"""`spool run`: the commands call the daemon's run endpoints and follow the run."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spoolhq.cli import run as run_cli
from spoolhq.cli.client import ApiClient
from spoolhq.cli.main import app
from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.review import Evidence
from spoolhq.services.runloop import Agents, FollowUp
from spoolhq.services.runs import KeptWork
from tests.conftest import AGENT_FIXTURES, REVIEW_FIXTURES, patch_module, run_git

runner = CliRunner()


@pytest.fixture
def daemon(run_client: TestClient, token: str, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Point `spool run` at the in-process app (with fake agents), polling fast."""

    def forward(request: httpx.Request) -> httpx.Response:
        response = run_client.request(
            request.method, request.url.path, content=request.content, headers=request.headers
        )
        # TestClient answers with httpx2 when it is installed (mcp, via the Agent SDK).
        return httpx.Response(
            response.status_code, headers=response.headers, content=response.content
        )

    monkeypatch.setattr(
        run_cli,
        "_client",
        lambda: ApiClient(str(run_client.base_url), token, transport=httpx.MockTransport(forward)),
    )
    monkeypatch.setattr(run_cli, "POLL_S", 0.02)
    return run_client


def test_status_with_no_run(daemon: TestClient) -> None:
    result = runner.invoke(app, ["run", "status", "demo"])
    assert result.exit_code == 0
    assert result.output == "no active run in 'demo'\n"


def test_follow_ups_prints_each_one_with_its_texts_on_one_line(
    daemon: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    none = runner.invoke(app, ["run", "follow-ups", "demo"])
    assert (none.exit_code, none.output) == (0, "no follow-ups in 'demo'\n")
    against = Evidence("b.py", "2")
    found = (
        FollowUp(
            "T02", "breaks", "a.py", "1", against, "Misses\nthe preset.", "Too soon.", "Wait."
        ),
        FollowUp("T01", "duplicates", "a.py", "f", against, "Again.", None, "Import it."),
    )
    monkeypatch.setattr("spoolhq.api.routers.runs.follow_ups", lambda log: found)
    assert runner.invoke(app, ["run", "follow-ups", "demo"]).output.splitlines() == [
        "T02 · breaks [a.py:1 and b.py:2]",
        "  problem: Misses the preset.",
        "  when: Too soon.",
        "  fix: Wait.",
        "T01 · duplicates [a.py:f and b.py:2]",
        "  problem: Again.",
        "  fix: Import it.",
    ]


def test_kept_prints_the_command_that_gets_each_back(
    daemon: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    none = runner.invoke(app, ["run", "kept", "demo"])
    assert (none.exit_code, none.output) == (0, "no kept work in 'demo'\n")
    ref = "refs/spoolhq/kept/T01/"
    found = [
        KeptWork("T01", 7, f"{ref}7", "abcdef0123", 3, "cancelled", "2026-12-01T10:00:00Z"),
        KeptWork("T01", 5, f"{ref}5", "1234567890", 1, "discarded", "2026-11-01T10:00:00Z"),
    ]
    monkeypatch.setattr("spoolhq.services.runloop.kept.kept_work", lambda log, repo: found)
    assert runner.invoke(app, ["run", "kept", "demo"]).output.splitlines() == [
        "T01 · run 7 · cancelled 2026-12-01T10:00:00Z · 3 commits (abcdef0)",
        f"  git switch -c <name> {ref}7",
        "T01 · run 5 · discarded 2026-11-01T10:00:00Z · 1 commit (1234567)",
        f"  git switch -c <name> {ref}5",
    ]


@pytest.mark.integration
def test_next_follows_the_run_to_its_end(daemon: TestClient, git_repo: Path) -> None:
    result = runner.invoke(app, ["run", "next", "demo"])

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0] == "T07 · Parse slugs · run 1"
    assert "T07 attempt 1 · implement (initial)" in lines
    assert any(line.startswith("T07 attempt 1 · commit · ") for line in lines)
    assert "T07 attempt 1 · gates · ✓ passed · no sandbox: test" in lines
    assert "T07 attempt 1 · review · approved" in lines
    assert any(line.startswith("T07 · integrate · merged ") for line in lines)
    assert lines[-1] == "T07 · done"
    status = runner.invoke(app, ["run", "status", "demo"])
    sha = run_git(git_repo, "rev-parse", "ticket/T07").strip()
    assert sha == run_git(git_repo, "rev-parse", "main").strip()
    assert status.exit_code == 0
    assert status.output == (
        f"no active run in 'demo'\nlast merged: T07 · {sha[:7]} · ticket/T07\n"
    )


@pytest.mark.integration
def test_integrate_merges_a_held_ticket(daemon: TestClient, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.run.integration = "hold"
    save_project(settings, projects_dir=projects_dir)
    held = runner.invoke(app, ["run", "next", "demo"])
    assert held.exit_code == 0, held.output
    assert held.output.splitlines()[-1].startswith(
        "T07 needs you: hold_mode (run.integration is hold); approve with "
        "`spool run approve demo T07`"
    )

    result = runner.invoke(app, ["run", "integrate", "demo", "T07"])

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert any(line.startswith("T07 · integrate · merged ") for line in lines)
    assert lines[-1] == "T07 · done"
    again = runner.invoke(app, ["run", "integrate", "demo", "T07"])
    assert again.exit_code == 1
    assert "error: T07 is done, not awaiting approval" in again.output


def test_status_of_an_active_run(monkeypatch: pytest.MonkeyPatch) -> None:
    current = {
        "active": True,
        "run": {"id": 12, "ticket_id": "T04", "status": "paused"},
        "attempts": 2,
        "input_tokens": 1000,
        "output_tokens": 234,
        "phases": [{"id": 9, "text": "T04 · paused · the implementer hit a usage limit"}],
    }
    monkeypatch.setattr(run_cli, "_call", lambda method, path, body=None: current)

    result = runner.invoke(app, ["run", "status", "demo"])

    assert result.output == (
        "run 12 · T04 · paused · 2 attempts · 1,234 tokens\n"
        "T04 · paused · the implementer hit a usage limit\n"
    )


def test_status_after_a_merge_shows_the_last_merged_ticket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current = {
        "active": False,
        "run": {"id": 3, "ticket_id": "T04", "status": "done"},
        "last_merged": {"ticket_id": "T04", "commit": "0123456789abcdef" * 2, "tag": "ticket/T04"},
    }
    monkeypatch.setattr(run_cli, "_call", lambda method, path, body=None: current)

    result = runner.invoke(app, ["run", "status", "demo"])

    assert result.output == "no active run in 'demo'\nlast merged: T04 · 0123456 · ticket/T04\n"


def test_errors_from_the_daemon_exit_1(daemon: TestClient) -> None:
    result = runner.invoke(app, ["run", "next", "demo", "T99"])
    assert result.exit_code == 1
    assert "error: ticket T99 not found in 'demo'" in result.output

    result = runner.invoke(app, ["run", "pause", "demo"])
    assert result.exit_code == 1
    assert "error: no active run in 'demo'" in result.output

    result = runner.invoke(app, ["run", "discard", "demo", "T07"])
    assert result.exit_code == 1
    assert "error: T07 is ready" in result.output


def test_ctrl_c_detaches(daemon: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(_seconds: float) -> None:
        raise KeyboardInterrupt

    patch_module(monkeypatch, run_cli, "time", sleep=interrupt)
    monkeypatch.setattr(
        run_cli,
        "_call",
        lambda method, path, body=None: {"phases": [], "working": True, "run": None},
    )

    result = runner.invoke(app, ["run", "all", "demo"])

    assert result.exit_code == 0
    assert result.output == "run continues in the daemon; spool run status to check\n"


@pytest.mark.integration
def test_cancel_resume_discard_and_status(
    daemon: TestClient, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A run that blocks: the implementer fails.
    loop = daemon.app.state.runloop  # type: ignore[attr-defined]
    implementer = FakeRunner(AGENT_FIXTURES / "error.jsonl")
    monkeypatch.setattr(loop, "agents", Agents(implementer, loop.agents.reviewer))
    result = runner.invoke(app, ["run", "next", "demo"])
    assert result.exit_code == 1
    assert result.output.splitlines()[-1].startswith("T07 · blocked · implementer error")

    result = runner.invoke(app, ["run", "discard", "demo", "T07"])
    assert (result.exit_code, result.output) == (0, "T07 discarded; it is ready again\n")
    result = runner.invoke(app, ["run", "cancel", "demo"])
    assert result.exit_code == 1
    assert "error: no active run in 'demo'" in result.output
    result = runner.invoke(app, ["run", "resume", "demo", "--run", "1"])
    assert "error: nothing to resume in 'demo'" in result.output


@pytest.mark.integration
def test_needs_human_waits_then_approve_merges(
    daemon: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop = daemon.app.state.runloop  # type: ignore[attr-defined]
    reviewer = FakeRunner(REVIEW_FIXTURES / "no_verdict.jsonl")
    monkeypatch.setattr(loop, "agents", Agents(loop.agents.implementer, reviewer))
    result = runner.invoke(app, ["run", "next", "demo"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[-1].startswith("T07 needs you: needs_human (")

    status = runner.invoke(app, ["run", "status", "demo"])
    assert "T07 · awaiting_approval · needs you: needs_human (" in status.output
    shown = runner.invoke(app, ["runs", "show", "demo", "1"])
    assert "policy:     approval · needs you: needs_human (" in shown.output

    refused = runner.invoke(app, ["run", "reject", "demo", "T07"])
    assert refused.exit_code == 1
    assert "error: say what should change with --note" in refused.output

    approved = runner.invoke(app, ["run", "approve", "demo", "T07"])
    assert approved.exit_code == 0, approved.output
    assert approved.output.splitlines()[-1] == "T07 · done"


def test_unblock_one_or_several(daemon: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    loop = daemon.app.state.runloop  # type: ignore[attr-defined]
    good = loop.agents
    implementer = FakeRunner(AGENT_FIXTURES / "error.jsonl")
    monkeypatch.setattr(loop, "agents", Agents(implementer, good.reviewer))
    assert runner.invoke(app, ["run", "next", "demo"]).exit_code == 1
    monkeypatch.setattr(loop, "agents", good)
    unblock = ["run", "unblock", "demo"]

    refused = runner.invoke(app, [*unblock, "T07"])
    assert "error: say what should change with --note" in refused.output
    several = runner.invoke(app, [*unblock, "T07", "T99", "--note", "fixed"])
    assert several.exit_code == 1
    assert "error: nothing was unblocked: T99 not found in 'demo'" in several.output

    long = runner.invoke(app, [*unblock, "T07", "--note", "🦊" * 20_001])
    assert long.exit_code == 1
    assert "error: The note is too long: 20,000 characters at most" in long.output

    done = runner.invoke(app, [*unblock, "T07", "--note", "🦊" * 20_000])
    assert done.exit_code == 0, done.output
    assert done.output.splitlines()[-1] == "T07 · done"
    assert loop.current("demo").mode == "ticket"  # one id: as the endpoint always did


def test_unblock_and_then_run_all(daemon: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, str, Any]] = []
    monkeypatch.setattr(run_cli, "_call", lambda *args: sent.append(args))
    monkeypatch.setattr(run_cli, "_follow", lambda _project: None)
    base = ["run", "unblock", "demo", "T05", "--note", "n"]
    runner.invoke(app, [*base, "--then", "run-all"])
    runner.invoke(app, [*base, "T06"])
    runner.invoke(app, [*base, "T06", "--then", "stop", "--no-reset-retries"])
    assert {path for _, path, _ in sent} == {"/api/projects/demo/run/unblock"}
    assert [(b["tickets"], b["then"], b["reset_retries"]) for _, _, b in sent] == [
        (["T05"], "run_all", True),
        (["T05", "T06"], "run_all", True),
        (["T05", "T06"], "stop", False),
    ]

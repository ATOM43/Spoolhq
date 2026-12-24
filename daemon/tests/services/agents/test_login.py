"""The login checks of Claude Code and Codex (T115): which login is found, what a failed
check says, and that ``CLAUDE_CODE_OAUTH_TOKEN`` reaches only the ``claude`` process."""

import dataclasses
import json
import logging
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    BackendInfo,
    Budget,
    ClaudeCliRunner,
    CodexCliRunner,
    login,
)
from spoolhq.services.agents.claude_cli import EXPIRED_HINT, LOGIN_HINT, NO_TOKEN_NOTE, expired
from spoolhq.services.agents.claude_config import child_env
from spoolhq.services.agents.codex_cli import LOGIN_HINT as CODEX_LOGIN_HINT
from spoolhq.services.agents.login import Probed, clean, probe, unchecked
from tests.conftest import AGENT_FIXTURES, AGENT_PROMPT, fake_claude_cmd, sandbox_which

TOKEN = "sk-ant-oat01-FAKE-recognisable-token-0123456789"  # noqa: S105 - a test value
TOKEN_VAR = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - a variable name
SUCCESS = AGENT_FIXTURES / "success_writes_file.jsonl"
PAST, FUTURE = "2020-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z"
COULD_NOT = "Could not check Claude Code's login: "
BWRAP = (
    "Claude Code could not start: bubblewrap is required for subprocess env scrubbing and "
    "isolation. Install with: sudo apt-get install -y bubblewrap"
)


@pytest.fixture(autouse=True)
def no_login_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (TOKEN_VAR, "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def fake(tmp_path: Path, *options: str, **kwargs: Any) -> ClaudeCliRunner:
    cmd = fake_claude_cmd(SUCCESS, tmp_path / "record.json", *options)
    return ClaudeCliRunner(
        claude_cmd=cmd,
        platform="linux",
        which=sandbox_which,
        home=tmp_path / "user-home",
        model="m",
        **kwargs,
    )


def answering(monkeypatch: pytest.MonkeyPatch, answer: Probed | None) -> BackendInfo:
    """What ``detect`` says when ``claude auth status`` gives ``answer``."""

    def _probe(self: ClaudeCliRunner, argv: list[str], env: dict[str, str]) -> Probed | None:
        return Probed(0, "2.1.358") if argv[-1] == "--version" else answer

    monkeypatch.setattr(ClaudeCliRunner, "_probe", _probe)
    return ClaudeCliRunner(claude_cmd=["claude"], platform="darwin").detect()


def run(
    agent: ClaudeCliRunner, policy: AgentPolicy, tmp_path: Path
) -> tuple[dict[str, Any], str, Any]:
    """What the child was given, everything the adapter reported, and its result."""
    events: list[AgentEvent] = []
    raw: list[dict[str, Any]] = []
    result = agent.run(
        AGENT_PROMPT,
        policy,
        Budget(max_turns=3, max_usd=None, max_tokens=None),
        on_event=events.append,
        on_raw=raw.append,
        cancel=threading.Event(),
    )
    record = json.loads((tmp_path / "record.json").read_text(encoding="utf-8"))
    return record, f"{events}{raw}{result}", result


@pytest.mark.integration
@pytest.mark.parametrize(
    ("options", "token", "source", "reason"),
    [
        ((), None, "saved", None),
        ((), TOKEN, "saved", None),
        (("--expires-at", FUTURE), None, "saved", None),
        (("--logged-out",), TOKEN, "oauth_token", None),
        (("--logged-out",), None, None, LOGIN_HINT + NO_TOKEN_NOTE),
        (("--logged-out",), "", None, LOGIN_HINT + NO_TOKEN_NOTE),
        (("--logged-out", "--refuse-token"), TOKEN, None, LOGIN_HINT),
        (("--expires-at", PAST), None, None, EXPIRED_HINT),
        # An expired login is a login: the variable is only for when there is none.
        (("--expires-at", PAST), TOKEN, None, EXPIRED_HINT),
    ],
)
def test_which_login_is_found(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    options: tuple[str, ...],
    token: str | None,
    source: str | None,
    reason: str | None,
) -> None:
    if token is not None:
        monkeypatch.setenv(TOKEN_VAR, token)
    info = fake(tmp_path, *options).detect()
    assert (info.login_source, info.reason) == (source, reason)
    assert info.usable is (source is not None)
    assert info.billing == ("subscription" if source else "unknown")
    assert info.login_problem == (EXPIRED_HINT if reason == EXPIRED_HINT else None)


@pytest.mark.integration
def test_the_token_comes_before_the_api_key(
    tmp_path: Path, policy: AgentPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TOKEN_VAR, TOKEN)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    record, _, _ = run(fake(tmp_path, "--logged-out"), policy, tmp_path)
    assert TOKEN_VAR in record["env"]
    assert "ANTHROPIC_API_KEY" not in record["env"]


@pytest.mark.integration
def test_the_token_reaches_the_child_environment_and_nothing_else(
    tmp_path: Path,
    policy: AgentPolicy,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv(TOKEN_VAR, TOKEN)
    empty = tmp_path / "empty.jsonl"  # no result: the error quotes stderr, which has the token
    empty.write_text("", encoding="utf-8")
    agent = fake(tmp_path, "--logged-out", "--scenario", str(empty), "--exit-code", "1")
    record, reported, result = run(agent, policy, tmp_path)
    assert TOKEN_VAR in record["env"]
    assert "token [redacted]" in (result.error or "")
    for text in (json.dumps(record), reported, caplog.text, repr(agent.detect())):
        assert TOKEN not in text
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and TOKEN in p.read_text("utf-8")]


@pytest.mark.integration
def test_a_saved_login_and_a_custom_endpoint_never_get_the_token(
    tmp_path: Path, policy: AgentPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TOKEN_VAR, TOKEN)
    record, _, _ = run(fake(tmp_path), policy, tmp_path)
    assert TOKEN_VAR not in record["env"]
    agent = fake(tmp_path, "--logged-out", base_url="http://localhost:11434")
    assert agent.detect().login_source is None
    record, _, _ = run(agent, policy, tmp_path)
    assert TOKEN_VAR not in record["env"]
    env = child_env(
        {TOKEN_VAR: TOKEN},
        billing="subscription",
        platform="linux",
        base_url="http://localhost:11434",
        oauth_token=True,
    )
    assert TOKEN_VAR not in env


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (Probed(None, ""), "no answer within 15 seconds"),
        (Probed(1, "", BWRAP), "it needs a working bubblewrap (bwrap); install or repair it"),
        (Probed(0, "hello there"), "unknown answer (exit 0): hello there"),
        (Probed(3, ""), "unknown answer (exit 3)"),
        (Probed(0, '{"orgName": "Acme'), "unknown answer (exit 0)"),
        (Probed(0, "{}"), "unknown answer (exit 0)"),
        (Probed(1, '{"loggedIn": true}'), "unknown answer (exit 1)"),
        (None, "it could not be started"),
    ],
)
def test_a_failed_check_never_says_not_logged_in(
    monkeypatch: pytest.MonkeyPatch, answer: Probed | None, message: str
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")  # not tried: a login may exist
    info = answering(monkeypatch, answer)
    assert info.reason == info.login_problem == COULD_NOT + message
    assert not info.usable
    assert info.billing == "unknown"


def test_a_check_that_hangs_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(login, "DETECT_TIMEOUT_S", 0.2)
    answer = probe([sys.executable, "-c", "import time; time.sleep(30)"], {})
    assert answer == Probed(None, "")


def test_quoted_output_is_short_and_holds_no_token_or_email() -> None:
    noisy = f"for me@example.com\n\x1b[31m{TOKEN} key sk-short own-secret " + "word " * 100
    text = clean(noisy, "own-secret")
    assert len(text) == 200
    assert text.startswith("for [removed] ")
    for private in ("example.com", "FAKE", "sk-short", "own-secret", "\n", "\x1b"):
        assert private not in text
    assert "me@" not in unchecked("X", Probed(1, "", "no account me@example.com"))


def test_an_expiry_that_cannot_be_read_is_ignored() -> None:
    assert expired(PAST) and expired("2020-01-01T00:00:00")
    assert not any(expired(value) for value in (None, 5, "soon", FUTURE))


@pytest.mark.parametrize(
    ("answer", "reason", "failed"),
    [
        (Probed(1, "", "Not logged in"), CODEX_LOGIN_HINT, False),
        (
            Probed(1, "", "Error checking login status: a@b.c"),
            "Could not check Codex CLI's login: unknown answer (exit 1): "
            "Error checking login status: [removed]",
            True,
        ),
        (
            Probed(None, ""),
            "Could not check Codex CLI's login: no answer within 15 seconds",
            True,
        ),
        (None, "Could not check Codex CLI's login: it could not be started", True),
    ],
)
def test_codex_tells_a_failed_check_from_no_login(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    answer: Probed | None,
    reason: str,
    failed: bool,
) -> None:
    monkeypatch.setattr(
        "spoolhq.services.agents.codex_cli.probe",
        lambda argv, env: Probed(0, "codex-cli 0.179.0") if argv[-1] == "--version" else answer,
    )
    info = CodexCliRunner(
        codex_cmd=["codex"], platform="darwin", system_config=tmp_path / "none.toml"
    ).detect()
    assert (info.logged_in, info.reason) == (False, reason)
    assert info.login_problem == (reason if failed else None)
    assert dataclasses.replace(info, logged_in=True).usable

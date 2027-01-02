"""Testing a backend and model with one tiny request (T82)."""

import json
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services import modelcheck as model_check
from spoolhq.services.agents import BackendInfo, FakeRunner, backends
from spoolhq.services.agents.codex_stream import CodexStreamParser
from spoolhq.services.agents.model import no_model
from spoolhq.services.modelcheck import check_model, classify
from tests.conftest import AGENT_FIXTURES, CODEX_FIXTURES, FakeBackend


def test_works_and_reports_the_model_the_backend_used(
    fake_backend: FakeBackend, home: Path
) -> None:
    fake_backend("claude-code-cli", FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl"))
    result = check_model("claude-code-cli", "claude-opus-5-5", None, home)
    assert result.outcome == "works"
    assert result.model_used == "claude-test-model"
    assert "claude-test-model" in result.message and "claude-opus-5-5" in result.message


def test_credits_required_is_a_refused_model_not_a_usage_limit(
    fake_backend: FakeBackend, home: Path
) -> None:
    fake_backend("claude-code-cli", FakeRunner(AGENT_FIXTURES / "credits_required.jsonl"))
    result = check_model("claude-code-cli", "claude-fable-5-2", None, home)
    assert result.outcome == "refused"
    assert "claude-fable-5-2" in result.message and "credits_required" in result.message


def test_a_codex_refusal_is_a_refused_model_not_no_answer(tmp_path: Path) -> None:
    parser = CodexStreamParser(tmp_path, read_only=True, model="gpt-6.1-sol")
    for line in (CODEX_FIXTURES / "model_refused.jsonl").read_text("utf-8").splitlines():
        parser.feed(json.loads(line))
    result = classify(parser.finish(), "codex-cli", "gpt-6.1-sol")
    assert result.outcome == "refused"
    assert "gpt-6.1-sol (model_not_supported)" in result.message
    assert result.model_used is None


def test_no_model_names_the_field_and_starts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no backend may be started")

    monkeypatch.setattr(model_check, "make_runner", boom)
    result = check_model("codex-cli", None, None, Path("unused"))
    assert result.outcome == "no_model"
    assert result.message == no_model("codex-cli")
    assert "agents.backends.codex-cli.model" in result.message


class LoggedOut(FakeRunner):
    def detect(self) -> BackendInfo:
        info = super().detect()
        return BackendInfo(**{**vars(info), "logged_in": False, "reason": "not logged in"})


def test_a_failed_login_check_is_not_a_logged_out_backend(
    fake_backend: FakeBackend, home: Path
) -> None:
    class Unchecked(FakeRunner):
        def detect(self) -> BackendInfo:
            info = {**vars(super().detect()), "logged_in": False}
            return BackendInfo(**{**info, "reason": "could not", "login_problem": "could not"})

    fake_backend("claude-code-cli", Unchecked([]))
    result = check_model("claude-code-cli", "m", None, home)
    assert (result.outcome, result.message) == ("unavailable", "could not")


def test_a_logged_out_backend_is_not_authenticated(fake_backend: FakeBackend, home: Path) -> None:
    fake_backend("claude-code-cli", LoggedOut(AGENT_FIXTURES / "success_writes_file.jsonl"))
    result = check_model("claude-code-cli", "claude-opus-5-5", None, home)
    assert (result.outcome, result.message) == ("not_authenticated", "not logged in")


def test_codex_does_not_claim_the_requested_model_was_used(
    fake_backend: FakeBackend, home: Path
) -> None:
    fake_backend("codex-cli", FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl"))
    result = check_model("codex-cli", "gpt-6.2-sol", None, home)
    assert result.outcome == "works"
    assert result.model_used is None
    assert "doesn't say" in result.message


@pytest.mark.parametrize(
    ("fixture", "outcome"), [("error.jsonl", "no_answer"), ("usage_limit.jsonl", "usage_limited")]
)
def test_other_failures_are_fixed_messages(
    fixture: str, outcome: str, fake_backend: FakeBackend, home: Path
) -> None:
    secret = "sk-ant-secret-0123456789"  # noqa: S105 - a test value
    runner = FakeRunner(
        AGENT_FIXTURES / fixture,
        render=lambda prompt, text: text.replace(
            '"is_error": true', f'"is_error": true, "result": "{secret}"'
        ),
    )
    fake_backend("claude-code-cli", runner)
    result = check_model("claude-code-cli", "claude-opus-5-5", None, home)
    assert result.outcome == outcome
    assert secret not in repr(result)


@pytest.mark.parametrize("fixture", ["error.jsonl", "usage_limit.jsonl", "credits_required.jsonl"])
def test_a_failure_names_the_model_and_the_effort(
    fixture: str, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str | None] = []

    def make(base_url: str | None, model: str | None, effort: str | None) -> FakeRunner:
        asked.append(effort)
        return FakeRunner(AGENT_FIXTURES / fixture)

    monkeypatch.setitem(backends.BACKENDS, "claude-code-cli", make)
    result = check_model("claude-code-cli", "claude-fable-5-2", None, home, "xhigh")
    assert asked == ["xhigh"]
    assert "claude-fable-5-2 at effort xhigh" in result.message

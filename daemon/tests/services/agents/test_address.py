"""The host that tells whether an agent's error was an outage (T158)."""

from types import SimpleNamespace

import pytest

from spoolhq.services.agents import AgentSdkRunner, ClaudeCliRunner, CodexCliRunner, FakeRunner
from spoolhq.services.agents.address import provider_url
from spoolhq.services.agents.endpoint import CustomEndpoint


def test_each_backends_address() -> None:
    assert provider_url(ClaudeCliRunner()) == "https://api.anthropic.com"
    assert provider_url(AgentSdkRunner()) == "https://api.anthropic.com"
    assert provider_url(ClaudeCliRunner(base_url="https://a.example")) == "https://a.example"
    assert provider_url(AgentSdkRunner(base_url="https://a.example")) == "https://a.example"
    assert provider_url(CodexCliRunner(base_url="https://a.example/v1")) == "https://a.example/v1"
    assert provider_url(FakeRunner([])) is None


@pytest.mark.parametrize(
    ("login", "address"),
    [
        ("chatgpt", "https://chatgpt.com"),
        ("api_key", "https://api.openai.com"),
        (None, "https://api.openai.com"),
    ],
)
def test_codex_uses_the_address_of_its_login(
    monkeypatch: pytest.MonkeyPatch, login: str | None, address: str
) -> None:
    runner = CodexCliRunner()
    monkeypatch.setattr(runner, "detect", lambda: SimpleNamespace(auth_method=login))
    assert provider_url(runner) == address


def test_a_named_endpoint_wins() -> None:
    named = CustomEndpoint("mine", None, "https://b.example/v1", "key")
    assert provider_url(CodexCliRunner(endpoint=named)) == "https://b.example/v1"

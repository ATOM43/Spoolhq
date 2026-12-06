"""Resolving the endpoint a project's role names, and refusing instead of falling back (T84)."""

from pathlib import Path
from typing import Any

import pytest
from keyring.errors import NoKeyringError
from pydantic import ValidationError

from spoolhq.services import endpoints as endpoints_module
from spoolhq.services.agents import CodexCliRunner
from spoolhq.services.agents.endpoint import RefusedRunner
from spoolhq.services.endpoints import (
    EndpointFields,
    add_endpoint,
    get_endpoint,
    set_context_window,
    update_endpoint,
)
from spoolhq.services.endpoints.resolve import (
    EndpointRefusal,
    endpoint_runner,
    first_refusal,
    resolve,
)
from spoolhq.services.projects import Agents
from tests.conftest import MemoryKeyring, patch_module

KEY = "sk-endpoint-key-0123456789"  # noqa: S105 - a fake value the tests look for
CODEX = "codex-cli"
MODEL = "qwythos-coder"


def define(home: Path, wire_api: Any = "responses", key: Any = KEY) -> None:
    home.mkdir(exist_ok=True)
    fields = EndpointFields(
        name="local-llm", base_url="http://127.0.0.1:11434/v1", wire_api=wire_api
    )
    add_endpoint(home, fields, key)


def refusal(home: Path, *args: Any, environ: dict[str, str] | None = None) -> str:
    with pytest.raises(EndpointRefusal) as raised:
        resolve(home, *args, environ=environ or {})
    return str(raised.value)


def test_a_defined_endpoint_resolves(home: Path) -> None:
    define(home)
    found = resolve(home, "local-llm", CODEX, MODEL, environ={})
    assert (found.base_url, found.key, found.provider) == (
        "http://127.0.0.1:11434/v1",
        KEY,
        "spoolhq_local-llm",
    )
    assert found.context_window is None
    assert KEY not in repr(found)


def test_an_endpoint_not_on_this_machine_refuses_naming_it(home: Path) -> None:
    message = refusal(home, "gone", CODEX, MODEL)
    assert "'gone'" in message
    assert "Settings → Agents on this machine" in message


def test_a_chat_endpoint_on_codex_refuses_saying_responses(home: Path) -> None:
    define(home, wire_api="chat")
    message = refusal(home, "local-llm", CODEX, MODEL)
    assert "Codex accepts responses only" in message


def test_no_key_from_either_source_refuses(home: Path) -> None:
    define(home, key=None)
    message = refusal(home, "local-llm", CODEX, MODEL)
    assert "has no key" in message and "SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM" in message


def test_another_backend_or_no_model_refuses(home: Path) -> None:
    define(home)
    assert "only codex-cli can" in refusal(home, "local-llm", "claude-code-cli", MODEL)
    assert "no model is set" in refusal(home, "local-llm", CODEX, None)


def test_the_environment_variable_wins_over_the_keychain(home: Path) -> None:
    define(home)
    env = {"SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM": "from-env"}
    assert resolve(home, "local-llm", CODEX, MODEL, environ=env).key == "from-env"


@pytest.fixture
def broken_keychain(keychain: MemoryKeyring, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object) -> None:
        raise NoKeyringError("no secret service")

    monkeypatch.setattr(keychain, "get_password", boom)


def test_a_broken_keychain_with_the_variable_set_resolves(
    home: Path, broken_keychain: None
) -> None:
    define(home, key=None)
    env = {"SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM": "from-env"}
    assert resolve(home, "local-llm", CODEX, MODEL, environ=env).key == "from-env"


@pytest.mark.usefixtures("broken_keychain")
def test_a_broken_keychain_without_the_variable_names_it(home: Path) -> None:
    define(home, key=None)
    message = refusal(home, "local-llm", CODEX, MODEL)
    assert "keychain is unavailable (NoKeyringError)" in message
    assert "set SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM instead" in message


def test_the_context_window_comes_from_this_machine(home: Path) -> None:
    define(home)
    set_context_window(home, "local-llm", MODEL, 24576)
    assert resolve(home, "local-llm", CODEX, MODEL, environ={}).context_window == 24576
    assert resolve(home, "local-llm", CODEX, "other", environ={}).context_window is None
    # Editing the endpoint keeps it; clearing it drops the key from the file.
    update_endpoint(home, EndpointFields(name="local-llm", base_url="http://localhost:1/v1"), None)
    assert get_endpoint(home, "local-llm").context_windows == {MODEL: 24576}
    set_context_window(home, "local-llm", MODEL, None)
    assert "context_windows" not in (home / "endpoints.yaml").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="context window"):
        set_context_window(home, "local-llm", MODEL, 0)


def test_a_refusal_never_builds_a_runner_for_anything_else(home: Path) -> None:
    refused = endpoint_runner(home, CODEX, "gone", MODEL)
    assert isinstance(refused, RefusedRunner)
    assert "'gone'" in (refused.detect().reason or "")
    define(home)
    found = endpoint_runner(home, CODEX, "local-llm", MODEL)
    assert isinstance(found, CodexCliRunner)
    assert found.endpoint is not None and found.model == MODEL and found.base_url is None


def test_first_refusal_names_the_role(home: Path) -> None:
    agents = Agents.model_validate(
        {"default": CODEX, "reviewer": {"endpoint": "gone", "model": MODEL}}
    )
    assert (first_refusal(agents, home) or "").startswith("the reviewer's endpoint 'gone'")
    assert first_refusal(Agents(), home) is None


@pytest.mark.parametrize("name", ["ollama", "openai", "lmstudio"])
def test_a_reserved_provider_id_is_refused_by_validation(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    # Today's prefix makes a collision impossible; this checks the guard behind it.
    patch_module(monkeypatch, endpoints_module, "codex_ids", provider_id=lambda n: n)
    with pytest.raises(ValidationError, match="built-in provider"):
        EndpointFields(name=name, base_url="http://127.0.0.1:11434/v1")
    patch_module(monkeypatch, endpoints_module, "codex_ids", provider_id=lambda n: "x" + n)
    EndpointFields(name=name, base_url="http://127.0.0.1:11434/v1")

"""Resolving the endpoint a project's role names, and refusing instead of falling back (T84)."""

import dataclasses
import tempfile
from pathlib import Path
from typing import Any

import pytest
from keyring.errors import NoKeyringError
from pydantic import ValidationError

from spoolhq.services import endpoints as endpoints_module
from spoolhq.services.agents import BackendInfo, CodexCliRunner
from spoolhq.services.agents.codex_cli import INSTALL_HINT, LOGIN_HINT
from spoolhq.services.agents.codex_config import NETWORK, policy_parts
from spoolhq.services.agents.endpoint import RefusedRunner
from spoolhq.services.agents.model import no_model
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
    first_problem,
    missing,
    needs_model,
    resolve,
    role_problem,
)
from spoolhq.services.projects import Agents, RoleSettings
from tests.conftest import FakeBackend, MemoryKeyring, patch_module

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


def info(**changes: Any) -> BackendInfo:
    ready = BackendInfo(
        name=CODEX,
        installed=True,
        version="1",
        logged_in=True,
        auth_method="chatgpt",
        billing="subscription",
        policy_enforceable=True,
        reason=None,
    )
    return dataclasses.replace(ready, **changes)


class Detected(CodexCliRunner):
    """A Codex adapter whose detection is given; starting an agent fails the test."""

    def __init__(self, found: BackendInfo, model: str | None = MODEL) -> None:
        super().__init__(model=model, allow_temp_worktree=True)
        self.found, self.asked = found, 0

    def detect(self) -> BackendInfo:
        self.asked += 1
        return self.found

    def run(self, *_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the check started an agent")


CODEX_AGENTS = Agents.model_validate({"default": CODEX, "backends": {CODEX: {"model": MODEL}}})


@pytest.mark.parametrize(
    ("changes", "wanted"),
    [
        ({}, None),
        ({"installed": False, "logged_in": False, "reason": INSTALL_HINT}, INSTALL_HINT),
        ({"logged_in": False, "reason": LOGIN_HINT}, "run: codex login"),
        (
            {"policy_enforceable": False, "reason": "Codex CLI 0.1.0 is too old; needs 0.166.0"},
            "0.1.0 is too old; needs 0.166.0",
        ),
    ],
)
def test_a_role_problem_names_the_role_and_the_fix(
    home: Path, fake_backend: FakeBackend, changes: dict[str, Any], wanted: str | None
) -> None:
    fake_backend(CODEX, Detected(info(**changes)))
    problem = role_problem(CODEX_AGENTS, "reviewer", home)
    if wanted is None:
        assert problem is None
    else:
        assert problem is not None and wanted in problem
        assert problem.startswith("the reviewer can't run: ")


@pytest.mark.parametrize("backend", ["claude-code-cli", CODEX, "claude-agent-sdk"])
def test_each_backend_needs_a_model(home: Path, backend: str) -> None:
    agents = Agents.model_validate({"default": backend})
    problem = role_problem(agents, "implementer", home)
    assert problem == f"the implementer can't run: {no_model(backend)}"


def test_codex_is_judged_on_the_roles_own_policy_parts(
    home: Path, fake_backend: FakeBackend
) -> None:
    parts = policy_parts(sandbox=True, denied_reads=True)
    parts["implementer"][NETWORK] = False
    found = info(policy_enforceable=False, policy_parts=parts)
    fake_backend(CODEX, Detected(found))
    assert role_problem(CODEX_AGENTS, "reviewer", home) is None
    problem = role_problem(CODEX_AGENTS, "implementer", home) or ""
    assert problem.startswith("the implementer can't run: backend 'codex-cli' can't enforce")


def test_a_worktrees_folder_codex_refuses_is_a_problem_for_the_roles_that_work_there(
    home: Path, fake_backend: FakeBackend
) -> None:
    runner = Detected(info())
    runner._allow_temp_worktree = False
    fake_backend(CODEX, runner)
    folder = Path(tempfile.gettempdir()) / "worktrees"
    problem = first_problem(CODEX_AGENTS, home, folder) or ""
    assert problem.startswith("the implementer can't run: backend 'codex-cli' can't run in a")
    assert "set worktrees_dir" in problem


def test_first_problem_asks_a_shared_backend_once(home: Path, fake_backend: FakeBackend) -> None:
    runner = Detected(info())
    fake_backend(CODEX, runner)
    assert first_problem(CODEX_AGENTS, home) is None
    assert runner.asked == 1


def test_an_endpoint_refusal_keeps_its_text(home: Path, fake_backend: FakeBackend) -> None:
    fake_backend(CODEX, Detected(info()))
    agents = CODEX_AGENTS.model_copy(
        update={"reviewer": RoleSettings(endpoint="gone", model=MODEL)}
    )
    assert first_problem(agents, home) == f"the reviewer's {missing('gone')}"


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


def test_needs_model() -> None:
    assert needs_model(Agents())
    assert not needs_model(CODEX_AGENTS)
    mixed = CODEX_AGENTS.model_copy(update={"reviewer": RoleSettings(backend="claude-code-cli")})
    assert not needs_model(mixed)  # the default can't help a role on another backend

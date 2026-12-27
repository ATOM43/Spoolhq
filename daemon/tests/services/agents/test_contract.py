"""The contract every agent adapter must pass, over a list of adapter cases.

Each case builds a runner that plays a recorded scenario: the Claude Code adapter
through the fake ``claude`` binary, the Codex CLI adapter through the same binary as
``codex``, the Agent SDK adapter through the real SDK client and a fake CLI that
speaks its control protocol (``fake_sdk_cli.py``), and the fake runner directly.
Adding an adapter means adding one ``AdapterCase``; its scenarios are the recorded transcripts in
``tests/fixtures/agents/claude/``, or its own recordings of the same runs
(``tests/fixtures/agents/codex/``).
"""

import dataclasses
import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import keyring
import pytest

from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    AgentRunner,
    AgentSdkRunner,
    Budget,
    ClaudeCliRunner,
    CodexCliRunner,
    FakeRunner,
    FileEdit,
    Outcome,
    PermissionDenied,
    RunResult,
    Started,
    ToolCall,
    Usage,
)
from tests.conftest import (
    AGENT_FIXTURES,
    AGENT_PROMPT,
    CODEX_FIXTURES,
    REFUSED_PROBE,
    TEST_API_KEY,
    fake_claude_cmd,
    fake_codex_cmd,
    fake_sdk_cmd,
    sandbox_which,
)
from tests.services.agents.test_claude_stream import RESET

BUDGET = Budget(max_turns=30, max_usd=None, max_tokens=None)
TIMEOUT_S = 10


def with_cache_reads(path: Path, scenario: Path) -> Path:
    """``scenario`` with 500 of each assistant message's input tokens read from the cache."""
    lines = []
    for line in scenario.read_text(encoding="utf-8").splitlines():
        message: dict[str, Any] = json.loads(line)
        if message["type"] == "assistant":
            message["message"]["usage"].update(input_tokens=100, cache_read_input_tokens=500)
        if message["type"] == "result":
            message["usage"].update(input_tokens=200, cache_read_input_tokens=1000)
        lines.append(json.dumps(message))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def with_codex_cache_reads(path: Path, scenario: Path) -> Path:
    """``scenario`` with 1,000 of the turn's 1,200 input tokens read from the cache."""
    lines = []
    for line in scenario.read_text(encoding="utf-8").splitlines():
        message: dict[str, Any] = json.loads(line)
        if message["type"] == "turn.completed":
            message["usage"].update(input_tokens=1200, cached_input_tokens=1000)
        lines.append(json.dumps(message))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@dataclass(frozen=True)
class AdapterCase:
    name: str
    make: Callable[[Path, Path, bool], AgentRunner]
    """``make(tmp_path, scenario, hang)``: a runner that plays ``scenario``, then, with
    ``hang``, keeps running for a minute like a stuck agent."""
    fixtures: Path = AGENT_FIXTURES
    shell_tool: str = "Bash"
    """The tool name a denied command is reported under."""
    structured_denials: bool = True
    """Whether the backend reports a refusal in a structured field (T98); Codex doesn't."""
    reports_reset: bool = True
    """Whether the backend reports when a usage limit resets."""
    cached: Callable[[Path, Path], Path] = with_cache_reads

    def scenario(self, name: str) -> Path:
        return self.fixtures / f"{name}.jsonl"


def claude_cli(
    tmp_path: Path, scenario: Path, hang: bool, model: str | None = "claude-test-model"
) -> AgentRunner:
    options = ("--sleep", "60") if hang else ()
    return ClaudeCliRunner(
        claude_cmd=fake_claude_cmd(scenario, tmp_path / "record.json", *options),
        platform="linux",
        which=sandbox_which,
        home=tmp_path / "user-home",
        model=model,
    )


def codex_cli(tmp_path: Path, scenario: Path, hang: bool) -> AgentRunner:
    options = ("--sleep", "60") if hang else ()
    return CodexCliRunner(
        codex_cmd=fake_codex_cmd(scenario, tmp_path / "record.json", *options),
        platform="linux",
        which=sandbox_which,
        home=tmp_path / "user-home",
        system_config=tmp_path / "no-system-config.toml",
        allow_temp_worktree=True,  # pytest's tmp_path is a temp folder
        model="codex-test-model",
        egress_probe=REFUSED_PROBE,
    )


def agent_sdk(tmp_path: Path, scenario: Path, hang: bool) -> AgentRunner:
    keyring.set_password("spoolhq", "anthropic", TEST_API_KEY)  # the per-test keychain
    options = ("--sleep", "60") if hang else ()
    return AgentSdkRunner(
        cli_cmd=fake_sdk_cmd(scenario, tmp_path / "record.json", *options),
        platform="linux",
        which=sandbox_which,
        home=tmp_path / "user-home",
        model="claude-test-model",
    )


def fake(tmp_path: Path, scenario: Path, hang: bool) -> AgentRunner:
    return FakeRunner(scenario, stall_s=60 if hang else 0)


CODEX = AdapterCase(
    "codex-cli",
    codex_cli,
    fixtures=CODEX_FIXTURES,
    shell_tool="command_execution",
    structured_denials=False,
    reports_reset=False,
    cached=with_codex_cache_reads,
)
ADAPTERS = [
    pytest.param(AdapterCase("claude-code-cli", claude_cli), marks=pytest.mark.integration),
    pytest.param(CODEX, marks=pytest.mark.integration),
    pytest.param(AdapterCase("claude-agent-sdk", agent_sdk), marks=pytest.mark.integration),
    pytest.param(AdapterCase("fake", fake)),
]


def run(
    runner: AgentRunner,
    policy: AgentPolicy,
    budget: Budget = BUDGET,
    on_event: Callable[[AgentEvent], None] | None = None,
    cancel: threading.Event | None = None,
) -> tuple[RunResult, list[AgentEvent]]:
    events: list[AgentEvent] = []

    def record(event: AgentEvent) -> None:
        events.append(event)
        if on_event is not None:
            on_event(event)

    result = runner.run(
        AGENT_PROMPT, policy, budget, on_event=record, cancel=cancel or threading.Event()
    )
    return result, events


@pytest.fixture(params=ADAPTERS, ids=lambda case: case.name)
def adapter(request: pytest.FixtureRequest) -> AdapterCase:
    case: AdapterCase = request.param
    return case


def test_a_run_that_creates_a_file(
    adapter: AdapterCase, tmp_path: Path, policy: AgentPolicy
) -> None:
    success = adapter.scenario("success_writes_file")
    result, events = run(adapter.make(tmp_path, success, False), policy)
    assert result.outcome is Outcome.COMPLETED
    assert result.files_changed == ("hello.txt",)
    assert any(isinstance(e, FileEdit) and e.path == "hello.txt" for e in events)
    assert isinstance(events[0], Started)


def test_a_denied_command_is_reported_and_logged(
    adapter: AdapterCase, tmp_path: Path, policy: AgentPolicy, caplog: pytest.LogCaptureFixture
) -> None:
    scenario = adapter.scenario("permission_denied")
    result, events = run(adapter.make(tmp_path, scenario, False), policy)
    denied = [event for event in events if isinstance(event, PermissionDenied)]
    if not adapter.structured_denials:  # a failed command, never a denial (T98)
        assert denied == []
        assert result.denials == ()
        return
    assert [event.tool for event in denied] == [adapter.shell_tool]
    assert result.denials == tuple(denied)
    assert any("python3" in record.getMessage() for record in caplog.records)


def test_a_usage_limit_pauses_with_the_reset_time(
    adapter: AdapterCase, tmp_path: Path, policy: AgentPolicy
) -> None:
    scenario = adapter.scenario("usage_limit")
    result, _ = run(adapter.make(tmp_path, scenario, False), policy)
    reset = RESET if adapter.reports_reset else None
    assert (result.outcome, result.reset_at) == (Outcome.USAGE_LIMITED, reset)
    if adapter.name not in ("fake", "claude-agent-sdk"):  # a process: its exit code is kept
        assert (result.error or "").startswith("usage limit (exit ")


# --- the Claude Code CLI's default model (T81) -----------------------------------------

CREDITS_REQUIRED = AGENT_FIXTURES / "credits_required.jsonl"
"""Claude Code 2.1.336 left to its default model, which this account may not use."""


@pytest.mark.integration
def test_claude_code_never_starts_without_a_model(tmp_path: Path, policy: AgentPolicy) -> None:
    # Without a model, the fake plays what the real CLI did: the default model refused.
    result, _ = run(claude_cli(tmp_path, CREDITS_REQUIRED, False, model=None), policy)
    assert result.outcome is Outcome.ERROR
    assert "agents.backends.claude-code-cli.model" in (result.error or "")
    assert not (tmp_path / "record.json").exists()  # the CLI never ran


@pytest.mark.parametrize(
    "make",
    [pytest.param(claude_cli, marks=pytest.mark.integration), pytest.param(fake)],
    ids=["claude-code-cli", "fake"],
)
def test_a_refused_model_is_an_error_not_a_pause(
    make: Callable[[Path, Path, bool], AgentRunner], tmp_path: Path, policy: AgentPolicy
) -> None:
    result, _ = run(make(tmp_path, CREDITS_REQUIRED, False), policy)
    assert (result.outcome, result.reset_at) == (Outcome.ERROR, None)
    assert "claude-fable-5-2 (credits_required)" in (result.error or "")


@pytest.mark.integration
def test_codex_refusing_a_model_is_an_error_not_a_pause(
    tmp_path: Path, policy: AgentPolicy
) -> None:
    # Recorded from Codex 0.166.0 on a ChatGPT login, asked for gpt-6.1-sol.
    result, _ = run(codex_cli(tmp_path, CODEX_FIXTURES / "model_refused.jsonl", False), policy)
    assert (result.outcome, result.reset_at) == (Outcome.ERROR, None)
    assert "codex-test-model (model_not_supported)" in (result.error or "")


def test_a_timeout(adapter: AdapterCase, tmp_path: Path, policy: AgentPolicy) -> None:
    # The run must start the fake CLI and write the file before the timeout: one second was
    # too short for a slow Windows runner (c2f56aa). The fake then sleeps 60 s, so any bound
    # well under that still tests the timeout.
    budget = Budget(max_turns=30, max_usd=None, max_tokens=None, timeout_s=TIMEOUT_S)
    result, _ = run(
        adapter.make(tmp_path, adapter.scenario("success_writes_file"), True), policy, budget
    )
    assert result.outcome is Outcome.TIMED_OUT
    assert result.files_changed == ("hello.txt",)


def test_a_cancel(adapter: AdapterCase, tmp_path: Path, policy: AgentPolicy) -> None:
    cancel = threading.Event()

    def on_event(event: AgentEvent) -> None:
        if isinstance(event, Started):
            cancel.set()

    scenario = adapter.scenario("success_writes_file")
    result, _ = run(
        adapter.make(tmp_path, scenario, True), policy, on_event=on_event, cancel=cancel
    )
    assert (result.outcome, result.error) == (Outcome.CANCELLED, None)


def test_usage_is_reported_and_weighted(
    adapter: AdapterCase, tmp_path: Path, policy: AgentPolicy
) -> None:
    scenario = adapter.cached(tmp_path / "cached.jsonl", adapter.scenario("success_writes_file"))
    # 1,500 raw tokens but 600 weighted (cache reads count a tenth): the budget holds.
    budget = Budget(max_turns=30, max_usd=None, max_tokens=1000)
    result, events = run(adapter.make(tmp_path, scenario, False), policy, budget)
    assert result.outcome is Outcome.COMPLETED
    usage = [event for event in events if isinstance(event, Usage)]
    assert sum(event.cache_read_tokens for event in usage) == 1000
    assert (result.input_tokens, result.output_tokens, result.cache_read_tokens) == (
        1200,
        300,
        1000,
    )
    assert result.weighted_tokens == 200 + 300 + 100

    # Over a smaller budget, the weighted count stops the run.
    budget = Budget(max_turns=30, max_usd=None, max_tokens=500)
    result, _ = run(adapter.make(tmp_path, scenario, True), policy, budget)
    assert result.outcome is Outcome.BUDGET_EXHAUSTED


# --- the project's own commands (T55) -------------------------------------------------

LINT = "just lint"
EXIT_CODE_RE = re.compile(r"exit(?:ed with)? code -?\d+", re.IGNORECASE)


def lint_failure(
    backend: str, command: str, result: RunResult, events: list[AgentEvent]
) -> str | None:
    """Why the agent couldn't run ``command`` and see its real exit code, or None.

    The contract every backend must meet for the implementer to check its own work.
    """
    prefix = f"backend '{backend}' fails the command contract: "
    if result.outcome is not Outcome.COMPLETED:
        return prefix + f"the run ended {result.outcome}: {result.error}"
    if any(command in denial.input_summary for denial in result.denials):
        return prefix + f"`{command}` was denied"
    if not any(isinstance(e, ToolCall) and command in e.input_summary for e in events):
        return prefix + f"`{command}` never ran"
    if EXIT_CODE_RE.search(result.summary) is None:
        return prefix + f"no exit code for `{command}` came back"
    return None


def test_the_agent_can_run_the_lint_command(
    adapter: AdapterCase, tmp_path: Path, policy: AgentPolicy
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    runner = adapter.make(tmp_path, adapter.scenario("runs_lint"), False)
    result, events = run(runner, dataclasses.replace(policy, scratch_dir=scratch))
    assert lint_failure(adapter.name, LINT, result, events) is None


@pytest.mark.parametrize("command", ["rm old.py", "mv a.py b.py", "FOO=1 grep -r x . | wc -l"])
def test_the_agent_can_delete_move_and_run_any_command(
    adapter: AdapterCase, tmp_path: Path, policy: AgentPolicy, command: str
) -> None:
    lines = adapter.scenario("runs_lint").read_text(encoding="utf-8").replace(LINT, command)
    scenario = tmp_path / "any.jsonl"
    scenario.write_text(lines, encoding="utf-8", newline="\n")
    result, events = run(adapter.make(tmp_path, scenario, False), policy)
    # The SDK's fake asks SpoolHQ's hook about each call, as its CLI does.
    assert lint_failure(adapter.name, command, result, events) is None


def test_a_policy_without_commands_fails_the_command_contract(worktree: Path, home: Path) -> None:
    policy = AgentPolicy.read_only_for(worktree, home)
    result, events = run(FakeRunner(AGENT_FIXTURES / "runs_lint.jsonl"), policy)
    failure = lint_failure("fake", LINT, result, events)
    assert failure is not None
    assert failure.startswith("backend 'fake' fails the command contract: the run ended error")
    assert "policy not enforced" in failure


SUBPROCESS_ADAPTERS = [param for param in ADAPTERS if param.values[0].name != "fake"]


@pytest.mark.parametrize("sandboxed", [True, False])
@pytest.mark.parametrize("case", SUBPROCESS_ADAPTERS, ids=lambda case: case.name)
def test_each_adapter_gets_the_offline_settings_and_their_folders(
    case: AdapterCase,
    sandboxed: bool,
    tmp_path: Path,
    policy: AgentPolicy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    runner = case.make(tmp_path, case.scenario("success_writes_file"), False)
    pnpm, cargo = tmp_path / "gate-cache" / "pnpm", tmp_path / "gate-cache" / "cargo"
    homes = {"PNPM_HOME": pnpm, "CARGO_HOME": cargo} if sandboxed else {}
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("CARGO_HOME", "/the/users/own")
    run(runner, policy.with_tools(scratch, homes))
    record = json.loads((tmp_path / "record.json").read_text(encoding="utf-8"))
    env = record["uv"] if "uv" in record else record["env"]
    assert {name: env[name] for name in ("UV_OFFLINE", "UV_FROZEN", "UV_CACHE_DIR")} == {
        "UV_OFFLINE": "1",
        "UV_FROZEN": "1",
        "UV_CACHE_DIR": str(scratch),
    }
    # The gates' pnpm and cargo folders (T118, T128), and none of the XDG_* variables they get.
    tools = record["tools"] if "uv" in record else env
    names = ("PNPM_HOME", "CARGO_HOME", "CARGO_NET_OFFLINE")
    expected = {name: str(folder) for name, folder in homes.items()}
    assert {name: tools[name] for name in names if tools.get(name)} == {
        **expected,
        "CARGO_NET_OFFLINE": "true",
    }
    logins = [str(cargo / "credentials.toml"), str(cargo / "credentials")] if sandboxed else []
    logins += ["~/.cargo/credentials.toml", "~/.cargo/credentials"]
    assert (record["xdg_data_home"] if "uv" in record else env.get("XDG_DATA_HOME")) is None
    assert not scratch.is_relative_to(policy.worktree)
    argv: list[str] = record["argv"]
    if case.name == "codex-cli":
        profile = next(arg for arg in argv if arg.startswith("permissions.spoolhq="))
        assert f'{json.dumps(str(scratch))}="write"' in profile
        assert profile.count('"write"') == 1
        assert all(f'{json.dumps(path)}="deny"' in profile for path in logins)
        assert f"{json.dumps(str(cargo))}=" not in profile  # readable, like the rest of the disk
        # On Linux: no route out but Codex's proxy, which allows no domain (T75).
        assert profile.endswith("network={enabled=true}}")
        assert "features.network_proxy=true" in argv
    else:
        settings = json.loads(argv[argv.index("--settings") + 1])
        assert settings["sandbox"]["filesystem"] == {
            "allowWrite": [str(scratch)],
            "denyWrite": [str(path) for path in policy.git_paths],
        }
        assert settings["sandbox"]["network"] == {"allowedDomains": [], "strictAllowlist": True}
        denied = [entry["path"] for entry in settings["sandbox"]["credentials"]["files"]]
        assert set(logins) <= set(denied) and str(cargo) not in denied

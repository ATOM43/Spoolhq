"""A role's effort level on each backend's command line (T176)."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import backend_names, make_runner
from spoolhq.services.agents.backends import EFFORT_LEVELS, effort_problem
from spoolhq.services.agents.claude_config import build_argv as claude_argv
from spoolhq.services.agents.codex_config import build_argv as codex_argv
from spoolhq.services.agents.model import AgentPolicy, Budget, Started
from tests.conftest import AGENT_FIXTURES, MemoryKeyring
from tests.services.agents import test_agent_sdk, test_claude_cli, test_codex_cli

BUDGET = Budget(max_turns=30, max_usd=None, max_tokens=None)
CLAUDE = ("low", "medium", "high", "xhigh", "max")


def without(argv: list[str], pair: list[str]) -> list[str]:
    """``argv`` without ``pair``, which must stand in it once, as two arguments."""
    [at] = [i for i in range(len(argv)) if argv[i : i + 2] == pair]
    return argv[:at] + argv[at + 2 :]


def test_every_backend_has_its_levels() -> None:
    assert set(EFFORT_LEVELS) == set(backend_names())
    assert EFFORT_LEVELS["claude-code-cli"] == EFFORT_LEVELS["claude-agent-sdk"] == CLAUDE
    assert EFFORT_LEVELS["codex-cli"] == ("low", "medium", "high", "xhigh")
    for name in backend_names():
        assert make_runner(name, model="m", effort="low").effort == "low"  # type: ignore[attr-defined]


def test_a_backend_without_levels_takes_none() -> None:
    problem = effort_problem("other", "low", custom_endpoint=False)
    assert problem == "other takes no effort level; remove it"


@pytest.mark.parametrize("level", CLAUDE)
def test_claude_gets_the_level_as_two_arguments(policy: AgentPolicy, level: str) -> None:
    plain = claude_argv(["claude"], policy, BUDGET, billing="api", model="m")
    argv = claude_argv(["claude"], policy, BUDGET, billing="api", model="m", effort=level)
    assert without(argv, ["--effort", level]) == plain
    assert "--effort" not in plain


@pytest.mark.parametrize("level", EFFORT_LEVELS["codex-cli"])
def test_codex_gets_the_level_as_an_override(policy: AgentPolicy, level: str) -> None:
    plain = codex_argv(["codex"], policy, model="m")
    argv = codex_argv(["codex"], policy, model="m", effort=level)
    assert without(argv, ["-c", f'model_reasoning_effort="{level}"']) == plain
    assert "model_reasoning_effort" not in " ".join(plain)


def _claude(tmp_path: Path, policy: AgentPolicy, effort: str | None) -> tuple[list[str], Any]:
    agent, recorder = test_claude_cli.runner(tmp_path), test_claude_cli.Recorder()
    agent.effort = effort
    test_claude_cli.run(agent, policy, recorder=recorder)
    return test_claude_cli.read_record(tmp_path)["argv"], recorder.events[0]


def _codex(tmp_path: Path, policy: AgentPolicy, effort: str | None) -> tuple[list[str], Any]:
    _, events = test_codex_cli.run(test_codex_cli.runner(tmp_path, effort=effort), policy)
    return test_codex_cli.read_record(tmp_path)["argv"], events[0]


def _sdk(tmp_path: Path, policy: AgentPolicy, effort: str | None) -> tuple[list[str], Any]:
    scenario = AGENT_FIXTURES / "success_writes_file.jsonl"
    agent = test_agent_sdk.runner(tmp_path, scenario, effort=effort)
    _, events, _ = test_agent_sdk.run(agent, policy)
    argv: list[str] = test_agent_sdk.record(tmp_path)["argv"]
    # Its config folder is a new one for each run.
    return [arg for arg in argv if "spoolhq-sdk-" not in arg], events[0]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("start", "pair"),
    [
        (_claude, ["--effort", "high"]),
        (_codex, ["-c", 'model_reasoning_effort="high"']),
        (_sdk, ["--effort", "high"]),
    ],
)
def test_a_run_passes_its_runners_effort_and_says_so_when_it_starts(
    start: Callable[..., tuple[list[str], Any]],
    pair: list[str],
    tmp_path: Path,
    policy: AgentPolicy,
    keychain: MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    keychain.set_password("spoolhq", "anthropic", "sk-ant-test")
    plain, started = start(tmp_path, policy, None)
    assert isinstance(started, Started) and started.effort is None
    argv, started = start(tmp_path, policy, "high")
    assert isinstance(started, Started) and started.effort == "high"
    assert without(argv, pair) == plain


@pytest.mark.integration
def test_the_daemons_own_effort_variable_never_reaches_claude(
    tmp_path: Path, policy: AgentPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Claude Code lets it win over ``--effort``."""
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "max")
    test_claude_cli.run(test_claude_cli.runner(tmp_path), policy)
    names = {name.upper() for name in test_claude_cli.read_record(tmp_path)["env"]}
    assert "CLAUDE_CODE_EFFORT_LEVEL" not in names

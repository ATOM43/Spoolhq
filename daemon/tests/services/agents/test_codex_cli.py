"""CodexCliRunner: detection, refusals, the command line and environment of a real process.

The process tests run ``fake_claude.py`` as the ``codex`` binary, with
``platform="linux"`` and a ``which`` that finds bwrap, so they run on every CI system.
"""

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    BackendUnavailableError,
    Budget,
    CodexCliRunner,
    Outcome,
    RunResult,
    Started,
    ToolResult,
    UnsafeSandboxError,
    codex_config,
)
from spoolhq.services.agents.codex_cli import INSTALL_HINT, LINUX_PACKAGES_REASON, LOGIN_HINT
from spoolhq.services.agents.codex_config import build_argv, child_env, with_codex_home
from spoolhq.services.agents.codex_stream import NO_COMMAND, SPOOLHQ_NOTE
from spoolhq.services.agents.endpoint import LOCAL_TOKEN, CustomEndpoint, RefusedRunner
from tests.conftest import (
    AGENT_PROMPT,
    AGENT_SECRETS,
    CODEX_FIXTURES,
    REFUSED_PROBE,
    MemoryKeyring,
    egress_probe_printing,
    fake_codex_cmd,
    patch_module,
    sandbox_which,
)

MODEL = "codex-test-model"
BUDGET = Budget(max_turns=30, max_usd=None, max_tokens=None)
SUCCESS = CODEX_FIXTURES / "success_writes_file.jsonl"
ALL_PARTS = {
    "planner": [
        "read-only",
        "approvals never asked",
        "network off",
        "denied reads",
        "commands only inside the sandbox",
    ],
    "implementer": [
        "writes confined to the worktree",
        "approvals never asked",
        "network off",
        "denied reads",
        "commands only inside the sandbox",
    ],
}


def runner(
    tmp_path: Path,
    *options: str,
    scenario: Path = SUCCESS,
    platform: str = "linux",
    which: Any = sandbox_which,
    system_config: Path | None = None,
    **kwargs: Any,
) -> CodexCliRunner:
    return CodexCliRunner(
        codex_cmd=fake_codex_cmd(scenario, tmp_path / "record.json", *options),
        platform=platform,
        which=which,
        home=tmp_path / "user-home",
        system_config=system_config or tmp_path / "no-system-config.toml",
        # pytest's tmp_path is a temp folder
        **{"allow_temp_worktree": True, "model": MODEL, "egress_probe": REFUSED_PROBE, **kwargs},
    )


def read_record(tmp_path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((tmp_path / "record.json").read_text(encoding="utf-8"))
    return data


def run(
    agent: CodexCliRunner,
    policy: AgentPolicy,
    budget: Budget = BUDGET,
    cancel: threading.Event | None = None,
) -> tuple[RunResult, list[AgentEvent]]:
    events: list[AgentEvent] = []
    result = agent.run(
        AGENT_PROMPT, policy, budget, on_event=events.append, cancel=cancel or threading.Event()
    )
    return result, events


def read_only(worktree: Path, home: Path, role: str = "reviewer") -> AgentPolicy:
    return AgentPolicy.read_only_for(worktree, home, role=role)


# --- detection ----------------------------------------------------------------------


def test_detect_reports_version_login_and_parts(tmp_path: Path) -> None:
    info = runner(tmp_path).detect()
    assert (info.name, info.installed, info.version) == ("codex-cli", True, "0.166.0")
    assert (info.logged_in, info.auth_method, info.billing) == (True, "chatgpt", "subscription")
    assert (info.usable, info.reason) == (True, None)
    assert {
        role: list(parts) for role, parts in info.policy_parts.items() if role != "reviewer"
    } == (ALL_PARTS)
    assert all(all(parts.values()) for parts in info.policy_parts.values())


def test_api_key_login_is_api_billing(tmp_path: Path) -> None:
    info = runner(tmp_path, "--auth-method", "api_key").detect()
    assert (info.auth_method, info.billing) == ("api_key", "api")


def test_not_logged_in_is_refused(tmp_path: Path, policy: AgentPolicy) -> None:
    agent = runner(tmp_path, "--logged-out")
    info = agent.detect()
    assert (info.logged_in, info.policy_enforceable, info.reason) == (False, True, LOGIN_HINT)
    with pytest.raises(BackendUnavailableError, match="codex login"):
        run(agent, policy)


def test_not_installed(tmp_path: Path, policy: AgentPolicy) -> None:
    agent = CodexCliRunner(which=lambda name: None, home=tmp_path)
    info = agent.detect()
    assert (info.installed, info.reason) == (False, INSTALL_HINT)
    with pytest.raises(BackendUnavailableError, match="not installed"):
        run(agent, policy)


def test_old_version_is_refused(tmp_path: Path, policy: AgentPolicy) -> None:
    agent = runner(tmp_path, "--version-string", "0.150.2")
    info = agent.detect()
    message = "Codex CLI 0.150.2 is too old; SpoolHQ needs 0.166.0 or newer (run: codex update)"
    assert (info.policy_enforceable, info.reason, info.policy_parts) == (False, message, {})
    with pytest.raises(BackendUnavailableError) as raised:
        run(agent, policy)
    assert str(raised.value) == message
    assert not (tmp_path / "record.json").exists()


def assert_refused(agent: CodexCliRunner, policy: AgentPolicy, part: str, tmp_path: Path) -> None:
    with pytest.raises(BackendUnavailableError) as raised:
        run(agent, policy)
    assert str(raised.value) == (
        f"backend 'codex-cli' can't enforce {part}; "
        f"choose another backend for the {policy.role} role"
    )
    assert not (tmp_path / "record.json").exists()  # nothing started


def test_linux_without_bubblewrap_refuses_every_role(
    tmp_path: Path, policy: AgentPolicy, worktree: Path, home: Path
) -> None:
    agent = runner(tmp_path, which=lambda name: None)
    info = agent.detect()
    assert (info.policy_enforceable, info.reason) == (False, LINUX_PACKAGES_REASON)
    assert info.policy_parts["implementer"]["approvals never asked"] is True
    assert_refused(agent, policy, "writes confined to the worktree", tmp_path)
    assert_refused(agent, read_only(worktree, home), "read-only", tmp_path)
    assert_refused(agent, read_only(worktree, home, "planner"), "read-only", tmp_path)


def test_native_windows_refuses_denied_reads(
    tmp_path: Path, policy: AgentPolicy, worktree: Path, home: Path
) -> None:
    agent = runner(tmp_path, platform="win32")
    info = agent.detect()
    assert info.policy_enforceable is False
    assert "WSL2" in (info.reason or "")
    assert info.policy_parts["reviewer"]["read-only"] is True
    assert_refused(agent, policy, "denied reads", tmp_path)
    assert_refused(agent, read_only(worktree, home), "denied reads", tmp_path)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ('sandbox_mode = "danger-full-access"\n', "sets sandbox_mode"),
        ("[sandbox_workspace_write]\nnetwork_access = true\n", "sets sandbox_workspace_write"),
        ("not = [toml\n", "cannot read"),
    ],
)
def test_a_system_config_with_the_old_sandbox_settings_is_refused(
    tmp_path: Path, policy: AgentPolicy, text: str, reason: str
) -> None:
    config = tmp_path / "config.toml"
    config.write_text(text, encoding="utf-8")
    agent = runner(tmp_path, system_config=config)
    assert reason in (agent.detect().reason or "")
    assert_refused(agent, policy, "writes confined to the worktree", tmp_path)

    config.write_text('model = "gpt-6.1-sol"\n', encoding="utf-8")
    assert agent.detect().usable


def test_macos_is_enforceable_and_others_are_not(tmp_path: Path) -> None:
    assert runner(tmp_path, platform="darwin", which=lambda name: None).detect().usable
    other = runner(tmp_path, platform="freebsd").detect()
    assert other.reason == "Codex's sandbox is not available on freebsd"


# --- running ------------------------------------------------------------------------


@pytest.mark.integration
def test_run_end_to_end(tmp_path: Path, policy: AgentPolicy, worktree: Path) -> None:
    result, events = run(runner(tmp_path), policy)
    assert isinstance(events[0], Started)
    assert (result.outcome, result.files_changed) == (Outcome.COMPLETED, ("hello.txt",))
    record = read_record(tmp_path)
    env = child_env(os.environ, platform="linux")
    home = tmp_path / "user-home"
    with_home = with_codex_home(policy, env, home=home, codex_exe=sys.executable)
    expected = build_argv([], with_home, model=MODEL, network_proxy=True)  # Linux (T75)
    assert record["argv"] == expected
    assert record["stdin"] == AGENT_PROMPT  # on stdin, never in argv
    assert AGENT_PROMPT not in record["argv"]
    assert Path(record["cwd"]).resolve() == worktree.resolve()


@pytest.mark.integration
def test_read_only_run(tmp_path: Path, worktree: Path, home: Path) -> None:
    scenario = tmp_path / "review.jsonl"
    lines = SUCCESS.read_text(encoding="utf-8").splitlines()
    scenario.write_text("\n".join(line for line in lines if "file_change" not in line))
    result, _ = run(runner(tmp_path, scenario=scenario), read_only(worktree, home))
    assert result.outcome is Outcome.COMPLETED
    argv = read_record(tmp_path)["argv"]
    assert 'extends=":workspace"' not in " ".join(argv)


@pytest.mark.integration
def test_environment_is_scrubbed_and_codex_home_is_untouched(
    tmp_path: Path, policy: AgentPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_home = tmp_path / "user-home"
    user_home.mkdir()
    for name in (*AGENT_SECRETS, "OPENAI_API_KEY", "CODEX_API_KEY"):
        monkeypatch.setenv(name, "secret-value")
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    run(runner(tmp_path), policy)
    record = read_record(tmp_path)
    names = {name.upper() for name in record["env"]}
    assert not {*AGENT_SECRETS, "OPENAI_API_KEY", "CODEX_API_KEY"} & names
    assert {"PATH", "HOME", "CODEX_HOME"} <= names
    # Codex's own folder is denied to the agent's commands, and SpoolHQ wrote nothing there.
    profile = " ".join(record["argv"])
    assert '"~/.codex"="deny"' in profile
    assert json.dumps(str(tmp_path / "codex-home")) + '="deny"' in profile
    assert not (user_home / ".codex").exists()
    assert not (tmp_path / "codex-home").exists()


@pytest.mark.integration
def test_a_custom_endpoint_never_gets_the_users_login(
    tmp_path: Path, policy: AgentPolicy, keychain: MemoryKeyring
) -> None:
    local = runner(tmp_path, base_url="http://localhost:11434/v1", model="qwen3-coder")
    info = local.detect()
    assert (info.usable, info.auth_method, info.billing) == (True, "endpoint token", "unknown")
    run(local, policy)
    record = read_record(tmp_path)
    assert record["codex_token"] == LOCAL_TOKEN
    argv = record["argv"]
    assert 'model_provider="spoolhq"' in argv
    assert argv[argv.index("--model") + 1] == "qwen3-coder"

    remote = runner(tmp_path, base_url="https://llm.example.com/v1")
    (tmp_path / "record.json").unlink()
    with pytest.raises(BackendUnavailableError) as raised:
        run(remote, policy)
    assert str(raised.value) == (
        "custom endpoint https://llm.example.com/v1 needs its own token; "
        "run spool secrets set endpoint:codex-cli"
    )
    assert not (tmp_path / "record.json").exists()

    keychain.passwords[("spoolhq", "endpoint:codex-cli")] = "stored-token"
    run(remote, policy)
    assert read_record(tmp_path)["codex_token"] == "stored-token"  # noqa: S105 - a test value


@pytest.mark.integration
def test_no_endpoint_means_no_token(tmp_path: Path, policy: AgentPolicy) -> None:
    run(runner(tmp_path), policy)
    record = read_record(tmp_path)
    assert record["codex_token"] is None
    assert not [arg for arg in record["argv"] if "model_provider" in arg]


@pytest.mark.integration
def test_a_given_model_wins(tmp_path: Path, policy: AgentPolicy) -> None:
    agent = runner(tmp_path, model="configured")
    agent.run(
        AGENT_PROMPT,
        policy,
        BUDGET,
        model="given",
        on_event=lambda e: None,
        cancel=threading.Event(),
    )
    argv = read_record(tmp_path)["argv"]
    assert argv[argv.index("--model") + 1] == "given"


@pytest.mark.integration
def test_the_configured_model_is_always_sent(tmp_path: Path, policy: AgentPolicy) -> None:
    run(runner(tmp_path), policy)
    argv = read_record(tmp_path)["argv"]
    assert argv[argv.index("--model") + 1] == MODEL
    assert "--ignore-user-config" in argv


def test_no_model_refuses_the_attempt_naming_the_field(tmp_path: Path, policy: AgentPolicy) -> None:
    # --ignore-user-config drops the user's model, so the CLI would pick its own default.
    agent = runner(tmp_path, model=None)
    agent.detect()
    (tmp_path / "record.json").unlink(missing_ok=True)
    result, _ = run(agent, policy)
    assert result.outcome is Outcome.ERROR
    assert "agents.backends.codex-cli.model" in (result.error or "")
    assert not (tmp_path / "record.json").exists()  # codex exec never started


@pytest.mark.integration
def test_usage_limit_through_the_binary(tmp_path: Path, policy: AgentPolicy) -> None:
    result, _ = run(runner(tmp_path, scenario=CODEX_FIXTURES / "usage_limit.jsonl"), policy)
    assert (result.outcome, result.reset_at) == (Outcome.USAGE_LIMITED, None)
    assert result.error == "usage limit (exit 0)\nfake claude: done"  # the shared Session's


@pytest.mark.integration
def test_a_turned_off_tool_stops_the_run(tmp_path: Path, policy: AgentPolicy) -> None:
    scenario = CODEX_FIXTURES / "web_search.jsonl"
    result, _ = run(runner(tmp_path, "--sleep", "60", scenario=scenario), policy)
    assert result.outcome is Outcome.ERROR
    assert (result.error or "").startswith("policy not enforced: Codex used web_search")


@pytest.mark.integration
def test_exit_without_completing_reports_code_and_stderr(
    tmp_path: Path, policy: AgentPolicy
) -> None:
    scenario = tmp_path / "cut.jsonl"
    scenario.write_text('{"type":"thread.started","thread_id":"t"}\n', encoding="utf-8")
    result, _ = run(runner(tmp_path, "--exit-code", "3", scenario=scenario), policy)
    assert result.outcome is Outcome.ERROR
    assert (result.error or "").startswith("Codex ended without completing its turn (exit 3)")
    assert "fake claude: done" in (result.error or "")


def test_worktree_overlapping_codex_home_is_refused(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex_home = tmp_path / "codex-home"
    worktree = codex_home / "wt"
    worktree.mkdir(parents=True)
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    policy = AgentPolicy.for_worktree(worktree, home, git_dir=home.parent / "main" / ".git")
    with pytest.raises(ValueError, match="overlaps"):
        run(runner(tmp_path), policy)


# --- worktrees in temp folders ---------------------------------------------------------


@pytest.fixture
def temps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Fake temp folders: a /tmp-style one, TMPDIR and tempfile.gettempdir()."""
    folders = {name: tmp_path / name for name in ("shared-tmp", "tmpdir", "gettempdir")}
    for folder in folders.values():
        folder.mkdir()
    monkeypatch.setattr(codex_config, "SHARED_TEMP", (str(folders["shared-tmp"]),))
    monkeypatch.setenv("TMPDIR", str(folders["tmpdir"]))
    gettempdir = str(folders["gettempdir"])
    patch_module(monkeypatch, codex_config, "tempfile", gettempdir=lambda: gettempdir)
    return folders


def refused_message(folder: Path) -> str:
    return (
        f"backend 'codex-cli' can't run in a worktree under {folder}: its sandbox can write "
        "anywhere there; set worktrees_dir outside temp folders"
    )


@pytest.mark.parametrize("where", ["shared-tmp", "tmpdir", "gettempdir"])
def test_a_worktree_in_a_temp_folder_is_refused(
    tmp_path: Path, home: Path, temps: dict[str, Path], where: str
) -> None:
    worktree = temps[where] / "wt"
    worktree.mkdir()
    agent = runner(tmp_path, allow_temp_worktree=False)
    with pytest.raises(BackendUnavailableError) as raised:
        run(
            agent,
            AgentPolicy.for_worktree(worktree, home, git_dir=home.parent / "main" / ".git"),
        )
    assert str(raised.value) == refused_message(temps[where])
    assert not (tmp_path / "record.json").exists()  # no codex process started


def test_a_symlink_into_a_temp_folder_is_refused(
    tmp_path: Path, home: Path, temps: dict[str, Path]
) -> None:
    target = temps["tmpdir"] / "wt"
    target.mkdir()
    link = tmp_path / "normal" / "wt"
    link.parent.mkdir()
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need privileges here")
    with pytest.raises(BackendUnavailableError) as raised:
        run(
            runner(tmp_path, allow_temp_worktree=False),
            AgentPolicy.for_worktree(link, home, git_dir=home.parent / "main" / ".git"),
        )
    assert str(raised.value) == refused_message(temps["tmpdir"])
    assert not (tmp_path / "record.json").exists()


@pytest.mark.integration
def test_a_worktree_outside_temp_folders_runs(
    tmp_path: Path, home: Path, temps: dict[str, Path]
) -> None:
    worktree = tmp_path / "normal" / "wt"
    worktree.mkdir(parents=True)
    result, _ = run(
        runner(tmp_path, allow_temp_worktree=False),
        AgentPolicy.for_worktree(worktree, home, git_dir=home.parent / "main" / ".git"),
    )
    assert result.outcome is Outcome.COMPLETED
    assert read_record(tmp_path)["argv"]


# --- the account's own model list (T82 follow-up) ---------------------------------------

DEBUG_MODELS = CODEX_FIXTURES / "debug_models.json"
"""``codex debug models`` from Codex 0.166.0 on a ChatGPT login, fields trimmed."""


def _printing(*code: str) -> CodexCliRunner:
    """A runner whose ``codex`` is a Python one-liner (it ignores ``debug models``)."""
    return CodexCliRunner(codex_cmd=[sys.executable, "-c", *code])


def test_list_models_keeps_only_the_models_codex_lists() -> None:
    runner = _printing("import sys; print(open(sys.argv[1]).read())", str(DEBUG_MODELS))
    assert runner.list_models() == ("gpt-6-luna", "gpt-5.6-luna")  # hidden ones left out


@pytest.mark.parametrize(
    "code",
    [
        "import sys; sys.exit(1)",
        "print('not json')",
        "print('{\"models\": [1]}')",
        "import sys; print('{}'); print('warning', file=sys.stderr)",
    ],
    ids=["fails", "not-json", "bad-entry", "no-models"],
)
def test_list_models_is_none_when_codex_cannot_say(code: str) -> None:
    assert _printing(code).list_models() is None


def test_list_models_is_none_without_codex() -> None:
    assert CodexCliRunner(which=lambda name: None).list_models() is None


# --- a named endpoint (T84) -----------------------------------------------------------

ENDPOINT = CustomEndpoint(
    name="local-llm",
    label=None,
    base_url="http://127.0.0.1:11434/v1",
    key="sk-endpoint-secret-0123",  # a fake value the tests look for
)


@pytest.mark.integration
def test_an_endpoint_key_reaches_the_child_environment_only(
    tmp_path: Path, policy: AgentPolicy
) -> None:
    agent = runner(tmp_path, endpoint=ENDPOINT, model="qwythos-coder")
    info = agent.detect()
    assert (info.usable, info.auth_method) == (True, "endpoint key")
    result, _ = run(agent, policy)
    record = read_record(tmp_path)
    assert record["endpoint_keys"] == {"SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM": ENDPOINT.key}
    assert ENDPOINT.key not in " ".join(record["argv"])
    assert 'model_provider="spoolhq_local-llm"' in record["argv"]
    assert record["codex_token"] is None
    assert ENDPOINT.key not in (result.error or "") + result.summary


@pytest.mark.integration
def test_an_error_quoting_the_key_has_it_redacted(tmp_path: Path, policy: AgentPolicy) -> None:
    scenario = tmp_path / "cut.jsonl"
    scenario.write_text('{"type":"thread.started","thread_id":"t"}\n', encoding="utf-8")
    agent = runner(tmp_path, "--exit-code", "3", scenario=scenario, endpoint=ENDPOINT)
    result, _ = run(agent, policy)
    assert "fake codex: key [redacted]" in (result.error or "")
    assert ENDPOINT.key not in (result.error or "")


def test_a_refused_runner_never_starts_an_agent(policy: AgentPolicy) -> None:
    refused = RefusedRunner("codex-cli", "endpoint 'gone' is not defined on this machine")
    assert refused.detect().reason == "endpoint 'gone' is not defined on this machine"
    assert not refused.detect().usable
    with pytest.raises(BackendUnavailableError, match="'gone' is not defined"):
        run(refused, policy)  # type: ignore[arg-type]


@pytest.mark.integration
def test_an_exec_that_ran_no_command_is_noted_in_the_raw_transcript(
    tmp_path: Path, worktree: Path, home: Path
) -> None:
    # The reviewer's T15 stream: one exec with no command in it, then its answer.
    exec_item = {"id": "item_1", "type": "tool_call", "tool": "exec"}
    lines = [
        {"type": "thread.started", "thread_id": "t"},
        {"type": "item.started", "item": exec_item},
        {"type": "item.completed", "item": exec_item},
        {"type": "item.completed", "item": {"id": "item_2", "type": "agent_message", "text": "x"}},
        {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}},
    ]
    scenario = tmp_path / "empty_exec.jsonl"
    scenario.write_text("\n".join(json.dumps(line) for line in lines), encoding="utf-8")
    raw: list[dict[str, Any]] = []
    events: list[AgentEvent] = []

    result = runner(tmp_path, scenario=scenario).run(
        AGENT_PROMPT,
        read_only(worktree, home),
        BUDGET,
        on_event=events.append,
        on_raw=raw.append,
        cancel=threading.Event(),
    )

    assert result.outcome is Outcome.COMPLETED
    note = {"type": SPOOLHQ_NOTE, "item_id": "item_1", "text": NO_COMMAND}
    assert raw[2:4] == [lines[2], note]  # right after the exec's own line
    assert ToolResult("item_1", NO_COMMAND, is_error=False) in events


# --- the egress check (T75) -----------------------------------------------------------


def test_the_implementer_session_starts_after_the_egress_check_in_its_own_sandbox(
    tmp_path: Path, policy: AgentPolicy
) -> None:
    result, _ = run(runner(tmp_path), policy)

    assert result.outcome is Outcome.COMPLETED
    checked = json.loads((tmp_path / "record.json.sandbox").read_text(encoding="utf-8"))
    session = read_record(tmp_path)["argv"]
    assert checked[:2] == ["sandbox", "-C"]
    assert checked[checked.index("--") + 1 :] == REFUSED_PROBE
    # The very profile of the session, the network proxy included (Linux).
    profile = [a for a in session if a.startswith("permissions.spoolhq=")]
    assert profile and profile[0] in checked
    assert "features.network_proxy=true" in checked and "features.network_proxy=true" in session


def test_a_session_whose_sandbox_lets_something_out_fails_and_never_starts(
    tmp_path: Path, policy: AgentPolicy
) -> None:
    agent = runner(tmp_path, egress_probe=egress_probe_printing(False, False, True))

    with pytest.raises(UnsafeSandboxError) as unsafe:
        run(agent, policy)

    assert str(unsafe.value) == (
        "egress check: the sandbox on linux let out: HTTP request to http://example.com/ (stub)"
    )
    assert not (tmp_path / "record.json").exists()  # codex exec never ran


def test_a_read_only_role_runs_no_egress_check(tmp_path: Path, worktree: Path, home: Path) -> None:
    agent = runner(tmp_path, egress_probe=egress_probe_printing(True, True, True))

    result, _ = run(agent, read_only(worktree, home))

    assert "egress" not in (result.error or "")
    assert (tmp_path / "record.json").exists()  # the session ran
    assert not (tmp_path / "record.json.sandbox").exists()

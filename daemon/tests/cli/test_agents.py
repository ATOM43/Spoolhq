"""`spool agents`: which agent backends are installed and usable."""

import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import agents as agents_cli
from spoolhq.cli import app
from spoolhq.services.agents import (
    AgentRunner,
    AgentSdkRunner,
    BackendInfo,
    ClaudeCliRunner,
    CodexCliRunner,
    FakeRunner,
)
from spoolhq.services.agents.claude_cli import INSTALL_HINT
from spoolhq.services.codegraph import Status
from spoolhq.services.endpoints import EndpointFields, add_endpoint
from spoolhq.services.projects import BackendSettings, RoleSettings, load_project, save_project
from tests.conftest import (
    AGENT_FIXTURES,
    CODEX_FIXTURES,
    TEST_API_KEY,
    FakeBackend,
    fake_claude_cmd,
    fake_codex_cmd,
    fake_sdk_cmd,
    sandbox_which,
)

runner = CliRunner()


@pytest.fixture(autouse=True)
def restore_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """`spool agents` extends this process's PATH; put it back after each test."""
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))


def use(monkeypatch: pytest.MonkeyPatch, agent: AgentRunner) -> None:
    monkeypatch.setattr(agents_cli, "available_runners", lambda: [agent])


@pytest.mark.integration
def test_lists_the_installed_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cmd = fake_claude_cmd(AGENT_FIXTURES / "success_writes_file.jsonl", tmp_path / "rec.json")
    use(monkeypatch, ClaudeCliRunner(claude_cmd=cmd, platform="linux", which=sandbox_which))
    result = runner.invoke(app, ["agents"])
    assert result.exit_code == 0, result.output
    assert result.output == (
        "claude-code-cli\n"
        "  installed  yes (2.1.302)\n"
        f"  path       {sys.executable}\n"
        "  login      yes (claude.ai, subscription, saved login)\n"
        "  policy     yes (enforceable)\n"
        "\n"
        "Graphify · not available on this system\n"
    )


@pytest.mark.parametrize(
    ("found", "text"),
    [
        (Status("ready", "0.9.92", 44_490_120), "Graphify 0.9.92 · ready"),
        (
            Status("not_downloaded", "0.9.92", 44_490_120),
            "Graphify 0.9.92 · is downloaded when it is first needed (44 MB)",
        ),
        (Status("unavailable"), "Graphify · not available on this system"),
    ],
)
def test_the_state_of_graphify(monkeypatch: pytest.MonkeyPatch, found: Status, text: str) -> None:
    use(monkeypatch, ClaudeCliRunner(which=lambda name: None))
    monkeypatch.setattr(agents_cli, "status", lambda home: found)
    result = runner.invoke(app, ["agents"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[-1] == text


@pytest.mark.integration
def test_codex_shows_what_it_enforces_per_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cmd = fake_codex_cmd(CODEX_FIXTURES / "success_writes_file.jsonl", tmp_path / "rec.json")
    codex = CodexCliRunner(
        codex_cmd=cmd,
        platform="win32",
        which=sandbox_which,
        system_config=tmp_path / "none.toml",
    )
    use(monkeypatch, codex)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    result = runner.invoke(app, ["agents"])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[:4] == [
        "codex-cli",
        "  installed  yes (0.166.0)",
        f"  path       {sys.executable}",
        "  login      yes (chatgpt, subscription)",
    ]
    assert lines[4].startswith("  policy     no: Codex's deny rules for credential files")
    assert lines[5:9] == [
        "  planner      read-only yes, approvals never asked yes, network off yes, "
        "denied reads no, commands only inside the sandbox no",
        "  implementer  writes confined to the worktree yes, approvals never asked yes, "
        "network off yes, denied reads no, commands only inside the sandbox no",
        "  reviewer     read-only yes, approvals never asked yes, network off yes, "
        "denied reads no, commands only inside the sandbox no",
        "  warning    as reviewer or planner it can run read-only shell commands",
    ]
    # The test home is under TMPDIR.
    assert lines[9].startswith(
        "  worktrees  no: backend 'codex-cli' can't run in a worktree under "
    )


def test_codex_worktrees_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agents_cli, "temp_worktree_refusal", lambda path, env: None)
    assert agents_cli.describe_worktrees(tmp_path) == f"  worktrees  ok ({tmp_path})"
    monkeypatch.setattr(agents_cli, "temp_worktree_refusal", lambda path, env: "refused")
    assert agents_cli.describe_worktrees(tmp_path) == "  worktrees  no: refused"


@pytest.mark.integration
def test_the_agent_sdk_shows_its_versions_the_key_and_the_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    cmd = fake_sdk_cmd(AGENT_FIXTURES / "success_writes_file.jsonl", tmp_path / "rec.json")
    use(monkeypatch, AgentSdkRunner(cli_cmd=cmd, platform="linux", which=sandbox_which))
    lines = runner.invoke(app, ["agents"]).output.splitlines()
    assert lines[:5] == [
        "claude-agent-sdk",
        "  installed  yes (0.2.176, PATH Claude Code 2.1.316)",
        f"  path       {sys.executable}",
        "  login      no (run: spool secrets set anthropic)",
        "  policy     yes (enforceable)",
    ]
    assert lines[6].startswith("  implementer  writes confined to the worktree yes")

    monkeypatch.setenv("ANTHROPIC_API_KEY", TEST_API_KEY)
    output = runner.invoke(app, ["agents"]).output
    assert "  login      yes (api key from environment, api)" in output
    assert TEST_API_KEY not in output


def test_codex_not_logged_in_says_codex_login() -> None:
    info = BackendInfo(
        name="codex-cli",
        installed=True,
        version="0.166.0",
        logged_in=False,
        auth_method=None,
        billing="unknown",
        policy_enforceable=True,
        reason="Codex CLI is not logged in; run: codex login",
    )
    assert agents_cli.describe(info)[2] == "  login      no (run: codex login)"


def test_nothing_installed_says_how_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, ClaudeCliRunner(which=lambda name: None))
    result = runner.invoke(app, ["agents"])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[:2] == ["claude-code-cli", "  installed  no"]
    assert "https://code.claude.com/docs/en/setup" in lines[2]
    assert "claude auth login" in lines[2]


def test_not_logged_in_and_not_enforceable() -> None:
    info = BackendInfo(
        name="claude-code-cli",
        installed=True,
        version="2.1.302",
        logged_in=False,
        auth_method="none",
        billing="unknown",
        policy_enforceable=False,
        reason="run SpoolHQ inside WSL2",
    )
    assert agents_cli.describe(info) == [
        "claude-code-cli",
        "  installed  yes (2.1.302)",
        "  login      no (run: claude auth login; or start SpoolHQ with "
        "CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY set)",
        "  policy     no: run SpoolHQ inside WSL2",
    ]


def test_a_failed_check_is_not_shown_as_logged_out(
    workspace: Path, projects_dir: Path, fake_backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = "import sys; print('2.1.302' if '--version' in sys.argv else 'what?')"
    agent = ClaudeCliRunner(
        claude_cmd=[sys.executable, "-c", code], platform="linux", which=sandbox_which, model="m"
    )
    message = "Could not check Claude Code's login: unknown answer (exit 0): what?"
    use(monkeypatch, agent)
    output = runner.invoke(app, ["agents"]).output
    assert f"  login      {message}\n" in output
    assert "claude auth login" not in output

    fake_backend("claude-code-cli", agent)
    result = runner.invoke(app, ["agents", "--project", "demo"])
    assert f"not ready: the planner can't run: {message}" in result.output


def test_backends_are_separated_by_a_blank_line(monkeypatch: pytest.MonkeyPatch) -> None:
    missing = ClaudeCliRunner(which=lambda name: None)
    monkeypatch.setattr(agents_cli, "available_runners", lambda: [missing, missing])
    result = runner.invoke(app, ["agents"])
    assert result.output.splitlines()[3:5] == ["", "claude-code-cli"]


def test_project_shows_each_roles_backend_model_its_source_and_endpoint(
    workspace: Path, projects_dir: Path, fake_backend: FakeBackend
) -> None:
    fake_backend("claude-code-cli", FakeRunner([]))
    fake_backend("fake-reviewer", ClaudeCliRunner(which=lambda name: None, model="m"))
    settings = load_project("demo", projects_dir=projects_dir)
    agents = settings.agents.model_copy(
        update={
            "planner": RoleSettings(model="claude-opus-x"),
            "reviewer": RoleSettings(backend="fake-reviewer"),
            "backends": {
                "claude-code-cli": BackendSettings(
                    base_url="http://localhost:11434", model="qwen3-coder"
                )
            },
        }
    )
    save_project(settings.model_copy(update={"agents": agents}), projects_dir=projects_dir)
    result = runner.invoke(app, ["agents", "--project", "demo"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "planner      claude-code-cli  model: claude-opus-x (from role)  "
        "effort: model's default  endpoint: http://localhost:11434  ready",
        "implementer  claude-code-cli  model: qwen3-coder (from backend)  "
        "effort: model's default  endpoint: http://localhost:11434  ready",
        "reviewer     fake-reviewer  model: default  effort: model's default  endpoint: default  "
        f"not ready: the reviewer can't run: {INSTALL_HINT}",
    ]


def test_project_shows_a_roles_effort(workspace: Path, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    agents = settings.agents.model_copy(update={"planner": RoleSettings(model="m", effort="high")})
    save_project(settings.model_copy(update={"agents": agents}), projects_dir=projects_dir)
    lines = runner.invoke(app, ["agents", "--project", "demo"]).stdout.splitlines()
    assert "  model: m (from role)  effort: high  endpoint: default  " in lines[0]
    assert "  effort: model's default  " in lines[1]


def test_project_warns_about_a_codex_reviewer(workspace: Path, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    agents = settings.agents.model_copy(update={"reviewer": RoleSettings(backend="codex-cli")})
    save_project(settings.model_copy(update={"agents": agents}), projects_dir=projects_dir)
    result = runner.invoke(app, ["agents", "--project", "demo"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[2].startswith("reviewer     codex-cli")
    assert result.stderr.splitlines() == [
        "warning: the reviewer uses codex-cli, which can run read-only shell commands "
        "(Claude Code's has no shell)"
    ]


def test_unknown_project_fails() -> None:
    result = runner.invoke(app, ["agents", "--project", "nope"])
    assert result.exit_code == 1
    assert "nope" in result.output


def test_agents_finds_a_cli_in_the_added_folders(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`spool agents` adds the daemon's folders to PATH and shows where a CLI was found."""
    bin_dir = tmp_path / "agent-bin"
    bin_dir.mkdir()
    home.mkdir()
    (home / "config.toml").write_text(f"extra_path = [{str(bin_dir)!r}]\n", "utf-8")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    seen: list[str] = []

    def which(name: str) -> str | None:
        seen.append(os.environ["PATH"])
        return None

    use(monkeypatch, ClaudeCliRunner(which=which))
    assert runner.invoke(app, ["agents"]).exit_code == 0
    assert seen and seen[0].split(os.pathsep)[-1] == str(bin_dir)


def test_project_shows_a_named_endpoint_and_why_it_refuses(
    workspace: Path, projects_dir: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready = FakeRunner([]).detect()
    monkeypatch.setattr(CodexCliRunner, "detect", lambda self: ready)
    monkeypatch.setattr(CodexCliRunner, "worktree_refusal", lambda self, worktree: None)
    home.mkdir(exist_ok=True)
    url = "http://127.0.0.1:11434/v1"
    add_endpoint(home, EndpointFields(name="local-llm", base_url=url), "placeholder")
    settings = load_project("demo", projects_dir=projects_dir)
    role = {"backend": "codex-cli", "model": "qwythos-coder"}
    agents = settings.agents.model_copy(
        update={
            "implementer": RoleSettings(**role, endpoint="local-llm"),
            "reviewer": RoleSettings(**role, endpoint="gone"),
        }
    )
    save_project(settings.model_copy(update={"agents": agents}), projects_dir=projects_dir)
    result = runner.invoke(app, ["agents", "--project", "demo"])
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[1].endswith(
        "model: qwythos-coder (from role)  effort: model's default  endpoint: local-llm  ready"
    )
    assert lines[2].endswith(
        "endpoint: gone  not ready: the reviewer's endpoint 'gone' is not defined on this "
        "machine; define it in Settings → Agents on this machine"
    )

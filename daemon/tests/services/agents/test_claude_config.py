"""claude_config: the command line, the settings, the environment and the worktree check."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from spoolhq.services.agents import (
    AgentPolicy,
    Budget,
    PolicyError,
    UnsafeSandboxError,
    claude_config,
)
from spoolhq.services.agents.claude_config import (
    build_argv,
    check_worktree,
    child_env,
    existing_stubs,
    remove_new_stubs,
    sandbox_settings,
)
from spoolhq.services.git import git_folder
from tests.conftest import AGENT_PROMPT, AGENT_SECRETS, run_git

BUDGET = Budget(max_turns=30, max_usd=None, max_tokens=None)


def settings_json(policy: AgentPolicy) -> str:
    return json.dumps(sandbox_settings(policy), separators=(",", ":"))


# --- command line -------------------------------------------------------------------


def test_argv_is_exactly_the_documented_command_line(policy: AgentPolicy, home: Path) -> None:
    argv = build_argv(["claude"], policy, BUDGET, billing="subscription")
    assert argv == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--restricted",
        "--setting-sources=",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--tools",
        "Read,Edit,Write,Glob,Grep,Bash",
        "--allowedTools",
        "Read",
        "Edit",
        "Write",
        "Glob",
        "Grep",
        "Bash",
        "--disallowedTools",
        "WebFetch",
        "WebSearch",
        "mcp__*",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--max-turns",
        "30",
        "--settings",
        settings_json(policy),
    ]


def test_budget_flag_only_for_api_billing(policy: AgentPolicy) -> None:
    budget = Budget(max_turns=5, max_usd=Decimal("2.50"), max_tokens=None)
    assert "--max-budget-usd" not in build_argv(["claude"], policy, budget, billing="subscription")
    assert "--max-budget-usd" not in build_argv(["claude"], policy, budget, billing="unknown")
    argv = build_argv(["claude"], policy, budget, billing="api", model="opus")
    index = argv.index("--max-budget-usd")
    assert argv[index : index + 4] == ["--max-budget-usd", "2.50", "--model", "opus"]
    assert argv[-2] == "--settings"


def test_no_prompt_and_no_skip_permissions_in_argv(policy: AgentPolicy) -> None:
    for billing in ("subscription", "api"):
        argv = build_argv(["claude"], policy, BUDGET, billing=billing, model="sonnet")  # type: ignore[arg-type]
        joined = " ".join(argv)
        assert AGENT_PROMPT not in joined
        assert "--dangerously-skip-permissions" not in joined
        assert "bypassPermissions" not in joined
        assert "--allow-dangerously-skip-permissions" not in joined


def test_settings_json(policy: AgentPolicy, home: Path) -> None:
    settings = json.loads(settings_json(policy))
    sandbox = settings["sandbox"]
    assert sandbox["enabled"] is True
    assert sandbox["failIfUnavailable"] is True
    assert sandbox["allowUnsandboxedCommands"] is False
    assert sandbox["autoAllowBashIfSandboxed"] is False
    assert sandbox["network"] == {"allowedDomains": [], "strictAllowlist": True}
    files = sandbox["credentials"]["files"]
    assert all(entry["mode"] == "deny" for entry in files)
    assert [entry["path"] for entry in files] == [
        "~/.ssh",
        "~/.aws",
        "~/.config/gh",
        "~/.gnupg",
        "~/.netrc",
        "~/.docker/config.json",
        "~/.kube",
        "~/.config/gcloud",
        "~/.azure",
        "~/.okta",
        "~/.vault-token",
        "~/.terraform.d/credentials.tfrc.json",
        "~/.terraformrc",
        "~/.git-credentials",
        "~/.config/git/credentials",
        "~/.npmrc",
        "~/.pypirc",
        "~/.local/share/keyrings",
        "~/.cargo/credentials.toml",
        "~/.cargo/credentials",
        "~/.claude",
        "~/.claude.json",
        str(home.resolve()),
    ]
    assert settings["disableAllHooks"] is True


def test_claude_codes_own_files_are_denied(policy: AgentPolicy) -> None:
    files = [
        entry["path"]
        for entry in json.loads(settings_json(policy))["sandbox"]["credentials"]["files"]
    ]
    assert {"~/.claude", "~/.claude.json"} <= set(files)


def test_claude_config_dir_is_denied_when_set(policy: AgentPolicy) -> None:
    moved = claude_config.with_config_dir(
        policy, {"PATH": "/usr/bin", "CLAUDE_CONFIG_DIR": "/srv/cfg"}
    )
    files = [entry["path"] for entry in sandbox_settings(moved)["sandbox"]["credentials"]["files"]]
    assert {"~/.claude", "~/.claude.json", "/srv/cfg"} <= set(files)
    assert claude_config.with_config_dir(policy, {"PATH": "/usr/bin"}) == policy
    windows = claude_config.with_config_dir(policy, {"claude_config_dir": "C:\\cfg"})
    assert windows.denied_read_paths[-1] == "C:\\cfg"


def test_worktree_inside_the_claude_folder_is_refused(tmp_path: Path, home: Path) -> None:
    user_home = tmp_path / "user-home"
    worktree = user_home / ".claude" / "projects" / "x"
    policy = AgentPolicy.for_worktree(worktree, home, git_dir=home.parent / "main" / ".git")
    with pytest.raises(PolicyError, match="overlaps ~/.claude, which agents may not read"):
        check_worktree(policy, user_home)


# --- environment --------------------------------------------------------------------


def parent_env() -> dict[str, str]:
    return {
        "PATH": "/usr/bin",
        "HOME": "/home/me",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "HTTPS_PROXY": "http://proxy:3128",
        "SYSTEMROOT": "C:\\Windows",
        "AWS_SECRET_ACCESS_KEY": "aws",
        "PYTHONPATH": "/evil",
        **{name: "secret" for name in AGENT_SECRETS},
    }


def test_child_env_is_an_allowlist() -> None:
    env = child_env(parent_env(), billing="subscription", platform="linux")
    assert env == {
        "PATH": "/usr/bin",
        "HOME": "/home/me",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "HTTPS_PROXY": "http://proxy:3128",
        "DISABLE_AUTOUPDATER": "1",
        "npm_config_verify_deps_before_run": "false",
        "SPOOLHQ_IN_RUN": "1",
    }


def test_api_billing_keeps_only_the_api_key() -> None:
    env = child_env(parent_env(), billing="api", platform="linux")
    assert env["ANTHROPIC_API_KEY"] == "secret"
    assert not {"GITHUB_TOKEN", "CLICKUP_TOKEN", "SPOOLHQ_TOKEN"} & set(env)


def test_a_custom_endpoint_gets_spoolhqs_token_and_no_login() -> None:
    parent = {
        **parent_env(),
        "ANTHROPIC_AUTH_TOKEN": "users-own",
        "CLAUDE_CODE_OAUTH_TOKEN": "users-login",
    }
    plain = child_env(parent, billing="api", platform="linux")
    assert "ANTHROPIC_AUTH_TOKEN" not in plain
    for billing in ("subscription", "api"):
        env = child_env(
            parent,
            billing=billing,
            platform="linux",
            base_url="https://llm.example.com",
            endpoint_token="spoolhq-token",  # noqa: S106 - a test value
        )
        assert env["ANTHROPIC_AUTH_TOKEN"] == "spoolhq-token"  # noqa: S105 - a test value
        assert env["ANTHROPIC_BASE_URL"] == "https://llm.example.com"
        assert not {"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"} & set(env)
        assert set(env) - set(plain) - {"ANTHROPIC_API_KEY"} == {
            "ANTHROPIC_AUTH_TOKEN",
            "ANTHROPIC_BASE_URL",
        }


def test_windows_variables_only_on_windows() -> None:
    parent = {**parent_env(), "Path": "C:\\bin", "ComSpec": "cmd.exe"}
    del parent["PATH"]
    env = child_env(parent, billing="subscription", platform="win32")
    assert env["SYSTEMROOT"] == "C:\\Windows"
    assert env["Path"] == "C:\\bin"  # names are matched without case on Windows
    assert env["ComSpec"] == "cmd.exe"
    assert "ANTHROPIC_API_KEY" not in env


# --- worktree checks ----------------------------------------------------------------


def test_worktree_must_not_be_or_contain_the_home(tmp_path: Path, home: Path) -> None:
    user_home = tmp_path / "users" / "me"
    (user_home / "code").mkdir(parents=True)
    for worktree, message in [
        (user_home, "must not contain the home folder"),
        (tmp_path / "users", "must not contain the home folder"),
        (user_home / ".ssh" / "inner", "overlaps ~/.ssh"),
        (user_home / ".config", "overlaps ~/.config/gh"),
    ]:
        policy = AgentPolicy.for_worktree(worktree, home, git_dir=home.parent / "main" / ".git")
        with pytest.raises(PolicyError, match=message):
            check_worktree(policy, user_home)
    fine = AgentPolicy.for_worktree(user_home / "code", home, git_dir=home.parent / "main" / ".git")
    check_worktree(fine, user_home)


# --- stubs ---------------------------------------------------------------------


@pytest.mark.parametrize("package", ["a-first", "left-pad", "zz-last"])
def test_stubs_with_content_are_kept(tmp_path: Path, home: Path, package: str) -> None:
    # The package's name decides whether the walk sees it before or after .bin.
    folder = tmp_path / "wt"
    (folder / "node_modules" / ".bin").mkdir(parents=True)
    (folder / "node_modules" / package).mkdir()
    (folder / "node_modules" / package / "index.js").write_text("x", encoding="utf-8")
    (folder / ".claude" / "agents").mkdir(parents=True)
    (folder / ".env").write_text("KEY=1\n", encoding="utf-8")
    (folder / ".npmrc").touch()
    removed = claude_config.remove_new_stubs(AgentPolicy.for_worktree(folder, home), frozenset())
    assert removed == [".npmrc", ".claude"]
    assert sorted(path.name for path in folder.iterdir()) == [".env", "node_modules"]
    assert (folder / "node_modules" / ".bin").is_dir()


def test_read_only_argv_has_only_the_read_tools(worktree: Path, home: Path) -> None:
    policy = AgentPolicy.read_only_for(worktree, home)
    argv = build_argv(["claude"], policy, BUDGET, billing="subscription")

    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep"
    allowed = argv[argv.index("--allowedTools") + 1 : argv.index("--disallowedTools")]
    assert allowed == ["Read", "Glob", "Grep"]
    assert not any("Bash(" in arg or arg in ("Edit", "Write") for arg in argv)
    assert "Edit" not in argv[argv.index("--tools") + 1]
    # The other layers are unchanged.
    other = AgentPolicy.for_worktree(worktree, home, git_dir=home.parent / "main" / ".git")
    writing = build_argv(["claude"], other, BUDGET, billing="subscription")
    for flag in ("--restricted", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in argv
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    # The same sandbox settings, but for the git folder its missing Bash can't write anyway.
    ours, theirs = json.loads(argv[-1]), json.loads(writing[-1])
    assert "denyWrite" not in ours["sandbox"]["filesystem"]
    assert theirs["sandbox"]["filesystem"].pop("denyWrite")
    assert ours == theirs


@pytest.mark.parametrize("role", ["implementer", "planner", "reviewer", "resolver"])
def test_no_role_can_leave_the_sandbox(worktree: Path, home: Path, role: str) -> None:
    if role == "implementer":
        policy = AgentPolicy.for_worktree(worktree, home, git_dir=home.parent / "main" / ".git")
    else:
        policy = AgentPolicy.read_only_for(worktree, home, role=role)
    argv = build_argv(["claude"], policy, BUDGET, billing="subscription")
    sandbox = json.loads(argv[-1])["sandbox"]
    assert sandbox["enabled"] is True and sandbox["failIfUnavailable"] is True
    assert sandbox["allowUnsandboxedCommands"] is False
    assert sandbox["autoAllowBashIfSandboxed"] is False
    assert "excludedCommands" not in sandbox
    joined = " ".join(argv)
    assert "dangerously" not in joined and "bypassPermissions" not in joined
    assert "Bash(" not in joined
    allowed = argv[argv.index("--allowedTools") + 1 : argv.index("--disallowedTools")]
    offered = argv[argv.index("--tools") + 1].split(",")
    assert allowed == offered
    assert ("Bash" in allowed) is (role == "implementer")


# --- git is read-only (T132) ----------------------------------------------------------


def linked(repo: Path, where: Path) -> Path:
    run_git(repo, "worktree", "add", "--quiet", "-b", "spool/T01", str(where))
    return where


@pytest.mark.integration
def test_the_git_folder_and_the_worktrees_git_file_cant_be_written(
    git_repo: Path, tmp_path: Path, home: Path
) -> None:
    worktree = linked(git_repo, tmp_path / "wt")
    policy = AgentPolicy.for_worktree(worktree, home, git_dir=git_folder(git_repo))
    denied = sandbox_settings(policy)["sandbox"]["filesystem"]["denyWrite"]
    assert denied == [str((git_repo / ".git").resolve()), str(worktree.resolve() / ".git")]


@pytest.mark.integration
@pytest.mark.usefixtures("symlinks")
def test_a_repository_reached_through_a_link_gives_the_real_paths(
    git_repo: Path, tmp_path: Path, home: Path
) -> None:
    worktree = linked(git_repo, tmp_path / "wt")
    (tmp_path / "repo-link").symlink_to(git_repo, target_is_directory=True)
    (tmp_path / "wt-link").symlink_to(worktree, target_is_directory=True)
    policy = AgentPolicy.for_worktree(
        tmp_path / "wt-link", home, git_dir=git_folder(tmp_path / "repo-link")
    )
    denied = sandbox_settings(policy)["sandbox"]["filesystem"]["denyWrite"]
    assert denied == [str((git_repo / ".git").resolve()), str(worktree.resolve() / ".git")]


def test_a_writing_agent_without_a_known_git_folder_is_refused(
    worktree: Path, home: Path, user_home: Path
) -> None:
    with pytest.raises(UnsafeSandboxError, match="git folder isn't known"):
        check_worktree(AgentPolicy.for_worktree(worktree, home), user_home)
    check_worktree(AgentPolicy.read_only_for(worktree, home), user_home)  # it has no Bash


def test_the_logins_claude_gets_never_reach_its_commands(policy: AgentPolicy) -> None:
    hidden = sandbox_settings(policy)["sandbox"]["credentials"]["envVars"]
    assert hidden == [
        {"name": name, "mode": "deny"}
        for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN")
    ]
    # Its own way to hide them opens /home, /tmp and /run for writing (T132).
    env = child_env(
        {**parent_env(), "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1"}, billing="api", platform="linux"
    )
    assert "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB" not in env


@pytest.mark.integration
def test_empty_files_left_in_the_git_folder_are_removed_and_content_stays(
    git_repo: Path, tmp_path: Path, home: Path
) -> None:
    worktree = linked(git_repo, tmp_path / "wt")
    common = git_repo / ".git"
    policy = AgentPolicy.for_worktree(worktree, home, git_dir=common)
    own = common / "worktrees" / "wt" / "config.worktree"
    own.write_text("", encoding="utf-8")  # empty, but was there
    before = existing_stubs(policy)
    (common / "config.worktree").touch()
    alternates = common / "objects" / "info" / "alternates"
    alternates.touch()
    assert remove_new_stubs(policy, before) == [
        ".git/config.worktree",
        ".git/objects/info/alternates",
    ]
    assert own.exists() and not alternates.exists()
    alternates.write_text("/elsewhere\n", encoding="utf-8", newline="\n")
    assert remove_new_stubs(policy, before) == []

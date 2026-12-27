"""AgentPolicy validation and the permission rules it produces."""

import dataclasses
from pathlib import Path

import pytest

from spoolhq.core.denied_paths import CREDENTIAL_PATHS, home_denials
from spoolhq.services.agents import AgentPolicy, Budget, PolicyError


def test_only_a_writing_policy_names_the_git_folder(
    worktree: Path, home: Path, tmp_path: Path
) -> None:
    git_dir = tmp_path / "main" / ".git"
    policy = AgentPolicy.for_worktree(worktree, home, git_dir=git_dir)
    assert policy.git_paths == (git_dir.resolve(), worktree.resolve() / ".git")
    assert AgentPolicy.for_worktree(worktree, home).git_paths == ()
    assert AgentPolicy.read_only_for(worktree, home).git_paths == ()
    # A folder that is its own repository names its .git once.
    alone = AgentPolicy.for_worktree(worktree, home, git_dir=worktree / ".git")
    assert alone.git_paths == (worktree.resolve() / ".git",)


def test_relative_worktree_is_refused(home: Path) -> None:
    with pytest.raises(PolicyError, match="must be an absolute path"):
        AgentPolicy.for_worktree(Path("wt"), home)


def test_worktree_containing_the_spoolhq_home_is_refused(tmp_path: Path, home: Path) -> None:
    with pytest.raises(PolicyError, match="must not contain the SpoolHQ home"):
        AgentPolicy.for_worktree(tmp_path, home)
    with pytest.raises(PolicyError, match="must not contain the SpoolHQ home"):
        AgentPolicy.for_worktree(home, home)


def test_denied_paths_are_the_credentials_and_the_spoolhq_home(worktree: Path, home: Path) -> None:
    policy = AgentPolicy.for_worktree(worktree, home)
    assert policy.denied_read_paths == (*CREDENTIAL_PATHS, str(home.resolve()))
    assert AgentPolicy.read_only_for(worktree, home).denied_read_paths == policy.denied_read_paths
    assert policy.network_domains == ()


def test_worktree_inside_the_home_keeps_its_own_path_readable(home: Path) -> None:
    # The default layout: <home>/worktrees/<project>/<ticket>.
    worktree = home / "worktrees" / "demo" / "T01"
    worktree.mkdir(parents=True)
    (home / "worktrees" / "demo" / "T02").mkdir()
    (home / "worktrees" / "other").mkdir()
    (home / "logs").mkdir()
    (home / "token").write_text("secret", encoding="utf-8")
    (home / "config.toml").write_text("", encoding="utf-8")
    root = home.resolve()
    assert home_denials(home, worktree) == (
        str(root / "token"),
        str(root / "config.toml"),
        str(root / "logs"),
        str(root / "worktrees" / "other"),
        str(root / "worktrees" / "demo" / "T02"),
    )


def test_token_is_denied_even_before_it_exists(home: Path) -> None:
    worktree = home / "worktrees" / "demo" / "T01"
    assert home_denials(home, worktree) == (str(home.resolve() / "token"),)


def test_budget_defaults_to_thirty_minutes() -> None:
    assert Budget(max_turns=30, max_usd=None, max_tokens=None).timeout_s == 1800


def test_the_tool_env_is_offline_uv_with_its_cache_in_the_scratch_folder(
    worktree: Path, home: Path, tmp_path: Path
) -> None:
    policy = AgentPolicy.for_worktree(worktree, home)
    assert policy.tool_env() == {}
    scratch = tmp_path / "scratch"
    assert dataclasses.replace(policy, scratch_dir=scratch).tool_env() == {
        "UV_OFFLINE": "1",
        "UV_FROZEN": "1",
        "UV_CACHE_DIR": str(scratch),
        "CARGO_NET_OFFLINE": "true",
    }
    # The gates' folders (T118, T128) and none of their XDG_* variables.
    homes = {"PNPM_HOME": tmp_path / "pnpm", "CARGO_HOME": tmp_path / "cargo"}
    with_tools = policy.with_tools(scratch, homes)
    assert with_tools.tool_env() == {
        **dataclasses.replace(policy, scratch_dir=scratch).tool_env(),
        "PNPM_HOME": str(tmp_path / "pnpm"),
        "CARGO_HOME": str(tmp_path / "cargo"),
    }
    # A login kept in the gates' cargo folder is denied, and so is the user's own.
    assert with_tools.denied_read_paths == (
        *policy.denied_read_paths,
        str(tmp_path / "cargo" / "credentials.toml"),
        str(tmp_path / "cargo" / "credentials"),
    )
    assert {"~/.cargo/credentials.toml", "~/.cargo/credentials"} <= set(policy.denied_read_paths)

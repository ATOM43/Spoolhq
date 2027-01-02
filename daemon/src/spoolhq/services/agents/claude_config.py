"""Claude Code's configuration for one run: the command line, the settings and the environment.

``build_argv`` and ``sandbox_settings`` turn an ``AgentPolicy`` into Claude Code's flags
and ``--settings`` object, ``child_env`` builds the allowlisted environment, and
``check_worktree`` refuses a worktree the sandbox could not protect. The empty stubs
Claude Code leaves behind are cleaned up here too. See ``docs/agents.md``.
"""

import dataclasses
import json
import os
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from spoolhq.core.agent_policy import allowed_env
from spoolhq.services.agents.claude_stream import CLAUDE_TOOLS, READ_ONLY_TOOLS
from spoolhq.services.agents.model import AgentPolicy, Billing, Budget, PolicyError
from spoolhq.services.agents.runner import UnsafeSandboxError

API_KEY_VAR = "ANTHROPIC_API_KEY"
OAUTH_TOKEN_VAR = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - a variable name
AUTH_TOKEN_VAR = "ANTHROPIC_AUTH_TOKEN"  # noqa: S105 - a variable name
BASE_URL_VAR = "ANTHROPIC_BASE_URL"
SECRET_VARS = (API_KEY_VAR, OAUTH_TOKEN_VAR, AUTH_TOKEN_VAR)
"""The credentials ``child_env`` can pass to ``claude``; its sandbox removes them from the
commands the agent runs. Never with ``CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1``: on Linux that
makes all of /home, /tmp and /run writable in the sandbox (2.1.316 and 2.1.358, T132)."""
ENV_SET = {
    "DISABLE_AUTOUPDATER": "1",
    # pnpm 10 would otherwise try to install from the network before each `pnpm run`;
    # the deps come from the gates' install.
    "npm_config_verify_deps_before_run": "false",
}

# Empty files and folders Claude Code can create in its working folder (mount points that
# write-protect them in the sandbox), and leaves behind. Removed after a run if they are new
# and still empty. ``.claude`` is the usual one; 2.1.302 made all of them with the env scrub.
STUBS = (
    ".env",
    ".env.development",
    ".env.development.local",
    ".env.local",
    ".env.production",
    ".env.production.local",
    ".env.test",
    ".env.test.local",
    ".gitmodules",
    ".npmrc",
    ".yarnrc",
    ".yarnrc.yml",
    "bunfig.toml",
    "package-lock.json",
    "package.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    ".claude",
    "node_modules",
)


def child_env(
    parent: Mapping[str, str],
    *,
    billing: Billing,
    platform: str,
    base_url: str | None = None,
    endpoint_token: str | None = None,
    oauth_token: bool = False,
) -> dict[str, str]:
    """The only environment the ``claude`` process gets: an allowlist, plus ENV_SET.

    ``ANTHROPIC_API_KEY`` is passed only for API billing; with it, Claude Code would
    bill the API instead of the subscription. ``oauth_token`` passes the parent's
    ``CLAUDE_CODE_OAUTH_TOKEN`` (T115), never with ``base_url``.
    ``base_url`` becomes ``ANTHROPIC_BASE_URL``
    (https://code.claude.com/docs/en/env-vars); the parent's own value never passes.
    With ``base_url``, ``endpoint_token`` becomes ``ANTHROPIC_AUTH_TOKEN``, which Claude
    Code sends instead of the saved subscription login, and no API key is passed
    (https://code.claude.com/docs/en/authentication#authentication-precedence).
    """
    login = {API_KEY_VAR} if billing == "api" else set()
    if oauth_token:
        login.add(OAUTH_TOKEN_VAR)
    env = allowed_env(parent, platform=platform, extra=login if base_url is None else ())
    env.update(ENV_SET)
    if base_url is not None:
        env[BASE_URL_VAR] = base_url
        if endpoint_token is not None:
            env[AUTH_TOKEN_VAR] = endpoint_token
    return env


def with_config_dir(policy: AgentPolicy, env: Mapping[str, str]) -> AgentPolicy:
    """``policy`` that also denies ``CLAUDE_CONFIG_DIR`` when ``env`` moves Claude Code's
    config folder away from ``~/.claude``."""
    config_dir = next(
        (value for name, value in env.items() if name.upper() == "CLAUDE_CONFIG_DIR"), None
    )
    if not config_dir or config_dir in policy.denied_read_paths:
        return policy
    return dataclasses.replace(policy, denied_read_paths=(*policy.denied_read_paths, config_dir))


def requested_tools(policy: AgentPolicy) -> tuple[str, ...]:
    """``--tools`` for ``policy``; ``init`` must list exactly these for a read-only one."""
    return READ_ONLY_TOOLS if policy.read_only else CLAUDE_TOOLS


def sandbox_settings(policy: AgentPolicy) -> dict[str, Any]:
    """The ``--settings`` object: a required OS sandbox, no network, no hooks."""
    filesystem = {
        # Besides the worktree and Claude Code's own $TMPDIR (T55).
        "allowWrite": [str(policy.scratch_dir)] if policy.scratch_dir is not None else [],
    }
    if policy.git_paths:
        # Claude Code lets commands write the main repository's .git otherwise; a deny wins.
        filesystem["denyWrite"] = [str(path) for path in policy.git_paths]
    return {
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            # Commands are approved by the Bash rule of a writing agent, never by this.
            "autoAllowBashIfSandboxed": False,
            "network": {
                "allowedDomains": list(policy.network_domains),
                "strictAllowlist": True,
            },
            "credentials": {
                "files": [{"path": path, "mode": "deny"} for path in policy.denied_read_paths],
                "envVars": [{"name": name, "mode": "deny"} for name in SECRET_VARS],
            },
            "filesystem": filesystem,
        },
        "disableAllHooks": True,
    }


def build_argv(
    claude_cmd: Sequence[str],
    policy: AgentPolicy,
    budget: Budget,
    *,
    billing: Billing,
    model: str | None = None,
    effort: str | None = None,
) -> list[str]:
    """The full ``claude`` command line. The prompt is never part of it."""
    argv = [
        *claude_cmd,
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--restricted",
        # No user, project or local settings files, hooks or plugins from them (T42).
        "--setting-sources=",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--tools",
        ",".join(requested_tools(policy)),
        "--allowedTools",
        *requested_tools(policy),  # Bash as a whole: the sandbox is the limit (T132)
        "--disallowedTools",
        "WebFetch",
        "WebSearch",
        "mcp__*",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--max-turns",
        str(budget.max_turns),
    ]
    if billing == "api" and budget.max_usd is not None:
        argv += ["--max-budget-usd", str(budget.max_usd)]
    if model is not None:
        argv += ["--model", model]
    if effort is not None:
        argv += ["--effort", effort]
    argv += ["--settings", json.dumps(sandbox_settings(policy), separators=(",", ":"))]
    return argv


def _stubs(policy: AgentPolicy) -> Iterator[tuple[str, Path]]:
    """(name, path) of every stub Claude Code can leave: in the worktree, and in the
    repository's git folder, whose files its sandbox protects one by one."""
    yield from ((name, policy.worktree / name) for name in STUBS)
    if policy.git_paths:
        common = policy.git_paths[0]
        for folder in (common, *sorted(common.glob("worktrees/*"))):
            yield ".git/config.worktree", folder / "config.worktree"
        yield ".git/objects/info/alternates", common / "objects" / "info" / "alternates"


def existing_stubs(policy: AgentPolicy) -> frozenset[Path]:
    return frozenset(path for _, path in _stubs(policy) if os.path.lexists(path))


def remove_new_stubs(policy: AgentPolicy, existed: frozenset[Path]) -> list[str]:
    """Remove the stubs that weren't there before and are still empty.

    A stub with content, or a folder with any file in it, is the agent's work and kept.
    Returns the names removed.
    """
    removed: list[str] = []
    for name, path in _stubs(policy):
        if path in existed or path.is_symlink():
            continue
        try:
            if path.is_file() and path.stat().st_size == 0:
                path.unlink()
                removed.append(name)
            elif path.is_dir() and _remove_empty_tree(path):
                removed.append(name)
        except OSError:
            continue
    return removed


def _remove_empty_tree(path: Path) -> bool:
    """Remove ``path`` if it holds only (nested) empty folders; otherwise touch nothing."""
    walked = list(os.walk(path, topdown=False))
    for root, dirs, files in walked:
        if files or any(Path(root, name).is_symlink() for name in dirs):
            return False
    for root, _, _ in walked:
        os.rmdir(root)
    return True


def expand_home(path: str, home: Path) -> Path:
    return home / path[2:] if path.startswith("~/") else Path(path)


def check_worktree(policy: AgentPolicy, home: Path) -> None:
    """Refuse a worktree that would let the agent write the home folder or a denied path.

    Sandboxed commands may write anywhere in the worktree, so it must not be the home
    folder, contain it, or overlap a path whose reads are denied. A writing agent also needs
    the git folder named: Claude Code's sandbox would let it write there.
    """
    if not policy.read_only and not policy.git_paths:
        raise UnsafeSandboxError(
            "the repository's git folder isn't known, so it can't be kept read-only for the agent"
        )
    worktree = policy.worktree.resolve()
    home = home.resolve()
    if worktree == home or worktree in home.parents:
        raise PolicyError(f"worktree {worktree} must not contain the home folder {home}")
    for denied in policy.denied_read_paths:
        target = expand_home(denied, home).resolve()
        if target == worktree or worktree in target.parents or target in worktree.parents:
            raise PolicyError(f"worktree {worktree} overlaps {denied}, which agents may not read")

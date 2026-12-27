"""Codex CLI's command line, permission profile, environment and policy parts."""

import dataclasses
import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from spoolhq.core.denied_paths import CREDENTIAL_PATHS
from spoolhq.services.agents import AgentPolicy
from spoolhq.services.agents.codex_config import (
    APPROVALS,
    DENIED_READS,
    EXTRA_FEATURES_OFF,
    NETWORK,
    READ_ONLY,
    SANDBOXED,
    WRITES,
    build_argv,
    child_env,
    install_dir,
    permission_profile,
    policy_parts,
    refusal,
    toml_string,
    uses_network_proxy,
    with_codex_home,
)
from spoolhq.services.agents.endpoint import CustomEndpoint
from tests.conftest import AGENT_PROMPT, AGENT_SECRETS

# Flags and modes that would weaken or skip Codex's sandbox or approvals.
FORBIDDEN = (
    "dangerously",
    "yolo",
    "danger-full-access",
    "full-auto",
    "approve-for-me",
    "skip-git-repo-check",
    "--sandbox",
    "--add-dir",
    "on-request",
    "auto_review",
)
OVERRIDES = [
    'approval_policy="never"',
    'default_permissions="spoolhq"',
    "<profile>",
    'web_search="disabled"',
    "features.apps=false",
    "features.plugins=false",
    "features.hooks=false",
    "features.multi_agent=false",
    "features.memories=false",
    *(f"features.{name}=false" for name in EXTRA_FEATURES_OFF),
    "allow_login_shell=false",
    "shell_environment_policy.ignore_default_excludes=false",
    'history.persistence="none"',
    "check_for_update_on_startup=false",
    "<trust>",
]


ELSEWHERE: dict[str, Any] = {"home": Path("/nonexistent-home"), "codex_exe": "/usr/bin/codex"}
"""``with_codex_home`` arguments for a Codex installed outside its own folder."""


def profile_of(argv: list[str]) -> dict[str, Any]:
    """The ``permissions.spoolhq`` table from ``argv``, parsed as TOML."""
    [override] = [arg for arg in argv if arg.startswith("permissions.spoolhq=")]
    table: dict[str, Any] = tomllib.loads(override)["permissions"]["spoolhq"]
    return table


def expected(policy: AgentPolicy, *extra: str) -> list[str]:
    head = ["codex", "exec", "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules"]
    argv = [*head, "--strict-config", "--cd", str(policy.worktree), *extra]
    for override in OVERRIDES:
        if override == "<profile>":
            override = f"permissions.spoolhq={permission_profile(policy)}"
        if override == "<trust>":
            worktree = json.dumps(str(policy.worktree))
            override = f'projects={{{worktree}={{trust_level="untrusted"}}}}'
        argv += ["-c", override]
    return [*argv, "-"]


def test_argv_for_the_implementer(policy: AgentPolicy) -> None:
    argv = build_argv(["codex"], policy)
    assert argv == expected(policy)
    profile = profile_of(argv)
    assert profile["extends"] == ":workspace"
    assert profile["network"] == {"enabled": False}
    assert profile["filesystem"] == {path: "deny" for path in policy.denied_read_paths}
    assert set(CREDENTIAL_PATHS) <= set(profile["filesystem"])


def test_the_scratch_folder_is_the_one_writable_path_added_and_the_network_stays_off(
    policy: AgentPolicy, tmp_path: Path
) -> None:
    profile = profile_of(build_argv(["codex"], dataclasses.replace(policy, scratch_dir=tmp_path)))
    assert profile["network"] == {"enabled": False}
    assert profile["extends"] == ":workspace"
    writable = {path for path, mode in profile["filesystem"].items() if mode != "deny"}
    assert writable == {str(tmp_path)}
    # A read-only role gets no writable folder, scratch or not.
    reviewer = AgentPolicy.read_only_for(policy.worktree, Path("/nonexistent-home"))
    reviewer = dataclasses.replace(reviewer, scratch_dir=tmp_path)
    assert str(tmp_path) not in profile_of(build_argv(["codex"], reviewer))["filesystem"]


def test_on_linux_the_implementer_gets_the_network_proxy_and_read_only_roles_dont(
    policy: AgentPolicy, worktree: Path, home: Path
) -> None:
    # T75: the seccomp network filter refused asyncio's self-pipe wakeup, so a TestClient
    # suite hung; the proxy keeps a private namespace and allows no domain.
    assert uses_network_proxy(policy, "linux")
    assert not uses_network_proxy(policy, "darwin")  # untested there: network stays off
    reviewer = AgentPolicy.read_only_for(worktree, home)
    assert not uses_network_proxy(reviewer, "linux")

    argv = build_argv(["codex"], policy, network_proxy=True)
    assert profile_of(argv)["network"] == {"enabled": True}
    proxy = argv.index("features.network_proxy=true")
    assert argv[proxy - 1] == "-c"
    assert argv[proxy - 2].startswith("permissions.spoolhq=")  # right after the profile
    assert not any("domains" in arg for arg in argv)  # no domain allowed
    off = build_argv(["codex"], policy)
    assert profile_of(off)["network"] == {"enabled": False}
    assert "features.network_proxy=true" not in off


def test_argv_for_a_read_only_role(worktree: Path, home: Path) -> None:
    for role in ("reviewer", "planner"):
        policy = AgentPolicy.read_only_for(worktree, home, role=role)
        argv = build_argv(["codex"], policy)
        assert argv == expected(policy)
        profile = profile_of(argv)
        assert "extends" not in profile  # no writes anywhere
        filesystem = profile["filesystem"]
        assert (filesystem[":root"], filesystem[":minimal"]) == ("deny", "read")
        assert filesystem[":workspace_roots"] == {".": "read"}
        assert "write" not in str(profile)
        assert all(filesystem[path] == "deny" for path in policy.denied_read_paths)
        assert profile["network"] == {"enabled": False}


def test_model_and_custom_endpoint(policy: AgentPolicy) -> None:
    argv = build_argv(
        ["codex"], policy, model="qwen3-coder", base_url='http://localhost:11434/v1?q="x"'
    )
    assert argv[argv.index("--model") + 1] == "qwen3-coder"
    flags = argv[argv.index("-c") : -1 : 2]
    assert 'model_provider="spoolhq"' in argv
    [provider] = [arg for arg in argv if arg.startswith("model_providers.spoolhq=")]
    assert tomllib.loads(provider)["model_providers"]["spoolhq"] == {
        "name": "SpoolHQ endpoint",
        "base_url": 'http://localhost:11434/v1?q="x"',
        "env_key": "SPOOLHQ_ENDPOINT_TOKEN_CODEX_CLI",
    }
    assert "requires_openai_auth" not in provider  # so no ChatGPT login is sent there
    assert set(flags) == {"-c"}
    assert "model_provider" not in " ".join(build_argv(["codex"], policy))


def test_no_bypass_flag_and_no_prompt(policy: AgentPolicy, worktree: Path, home: Path) -> None:
    for each in (policy, AgentPolicy.read_only_for(worktree, home)):
        argv = build_argv(["codex"], each, model="m", base_url="https://llm.example.com")
        assert argv[-1] == "-"  # the prompt comes from stdin
        assert AGENT_PROMPT not in argv
        assert not [arg for arg in argv for word in FORBIDDEN if word in arg]


def test_paths_are_quoted_for_toml(tmp_path: Path) -> None:
    # Quotes and backslashes come through CODEX_HOME; Windows folder names can't hold quotes.
    worktree = tmp_path / "tree with spaces"
    worktree.mkdir()
    policy = AgentPolicy.for_worktree(worktree, tmp_path / "spool-home")
    odd = with_codex_home(policy, {"CODEX_HOME": 'C:\\Users\\me\\"codex"'}, **ELSEWHERE)
    profile = profile_of(build_argv(["codex"], odd))
    assert profile["filesystem"]['C:\\Users\\me\\"codex"'] == "deny"


def test_codex_home_is_denied(policy: AgentPolicy) -> None:
    denied = with_codex_home(policy, {}, **ELSEWHERE).denied_read_paths
    assert denied == (*policy.denied_read_paths, "~/.codex")
    custom = with_codex_home(policy, {"CODEX_HOME": "/srv/codex"}, **ELSEWHERE)
    assert custom.denied_read_paths[-2:] == ("~/.codex", "/srv/codex")
    assert with_codex_home(custom, {"CODEX_HOME": "/srv/codex"}, **ELSEWHERE) == custom


def standalone_install(user_home: Path) -> Path:
    """The standalone installer's layout, as real Codex 0.166.0 leaves it."""
    codex = user_home / ".codex"
    release = codex / "packages" / "standalone" / "releases" / "0.166.0-x86_64"
    (release / "bin").mkdir(parents=True)
    (release / "bin" / "codex").write_text("", encoding="utf-8")
    (release / "codex-path").mkdir()
    (codex / "packages" / "standalone" / "current").symlink_to(release)
    (codex / "auth.json").write_text("{}", encoding="utf-8")
    (codex / "sessions").mkdir()
    return release


def test_codex_installed_in_its_own_folder_stays_runnable(
    policy: AgentPolicy, tmp_path: Path
) -> None:
    # Regression: denying all of ~/.codex hid the binary Codex runs inside bwrap.
    user_home = tmp_path / "me"
    release = standalone_install(user_home)
    codex = (user_home / ".codex").resolve()
    exe = str(codex / "packages" / "standalone" / "current" / "bin" / "codex")
    denied = with_codex_home(policy, {}, home=user_home, codex_exe=exe).denied_read_paths
    added = denied[len(policy.denied_read_paths) :]
    assert added == (str(codex / "auth.json"), str(codex / "sessions"))
    assert str(codex / "packages" / "standalone" / "current") not in added  # a symlink
    assert not any(release.resolve().is_relative_to(path) for path in added)


def test_a_read_only_profile_can_read_codex_itself(
    worktree: Path, home: Path, tmp_path: Path
) -> None:
    exe = str(tmp_path / "release" / "bin" / "codex")  # absolute on every OS
    release = str(install_dir(exe))
    profile = profile_of(build_argv([exe], AgentPolicy.read_only_for(worktree, home)))
    assert profile["filesystem"][release] == "read"
    writing = profile_of(build_argv([exe], AgentPolicy.for_worktree(worktree, home)))
    assert release not in writing["filesystem"]


def test_child_env_is_an_allowlist() -> None:
    parent = {
        "PATH": "/usr/bin",
        "HOME": "/home/me",
        "CODEX_HOME": "/home/me/.codex-alt",
        "CODEX_CA_CERTIFICATE": "/etc/ssl/corp.pem",
        "OPENAI_API_KEY": "sk-secret",
        "CODEX_API_KEY": "sk-secret",
        "SPOOLHQ_ENDPOINT_TOKEN_CODEX_CLI": "parent-token",
        **{name: "secret" for name in AGENT_SECRETS},
    }
    env = child_env(parent, platform="linux")
    assert env == {
        "PATH": "/usr/bin",
        "HOME": "/home/me",
        "CODEX_HOME": "/home/me/.codex-alt",
        "CODEX_CA_CERTIFICATE": "/etc/ssl/corp.pem",
        "npm_config_verify_deps_before_run": "false",
        "SPOOLHQ_IN_RUN": "1",
    }
    with_token = child_env(parent, platform="linux", endpoint_token="spool-token")  # noqa: S106
    assert set(with_token) - set(env) == {"SPOOLHQ_ENDPOINT_TOKEN_CODEX_CLI"}
    assert with_token["SPOOLHQ_ENDPOINT_TOKEN_CODEX_CLI"] == "spool-token"  # noqa: S105


def test_every_part_is_enforced_with_the_sandbox() -> None:
    parts = policy_parts(sandbox=True, denied_reads=True)
    assert parts == {
        "planner": dict.fromkeys((READ_ONLY, APPROVALS, NETWORK, DENIED_READS, SANDBOXED), True),
        "implementer": dict.fromkeys((WRITES, APPROVALS, NETWORK, DENIED_READS, SANDBOXED), True),
        "reviewer": dict.fromkeys((READ_ONLY, APPROVALS, NETWORK, DENIED_READS, SANDBOXED), True),
    }


@pytest.mark.parametrize(
    ("sandbox", "denied_reads", "role", "part"),
    [
        (False, True, "implementer", WRITES),
        (False, True, "reviewer", READ_ONLY),
        (False, True, "planner", READ_ONLY),
        (True, False, "implementer", DENIED_READS),
        (True, False, "reviewer", DENIED_READS),
    ],
)
def test_a_missing_part_is_refused_by_name(
    sandbox: bool, denied_reads: bool, role: str, part: str, worktree: Path, home: Path
) -> None:
    if role == "implementer":
        policy = AgentPolicy.for_worktree(worktree, home)
    else:
        policy = AgentPolicy.read_only_for(worktree, home, role=role)
    parts = policy_parts(sandbox=sandbox, denied_reads=denied_reads)
    assert refusal(policy, parts) == (
        f"backend 'codex-cli' can't enforce {part}; choose another backend for the {role} role"
    )
    assert refusal(policy, policy_parts(sandbox=True, denied_reads=True)) is None


def test_each_part_is_checked(policy: AgentPolicy) -> None:
    for part in (WRITES, APPROVALS, NETWORK, DENIED_READS, SANDBOXED):
        parts = policy_parts(sandbox=True, denied_reads=True)
        parts["implementer"][part] = False
        message = refusal(policy, parts)
        assert message is not None
        assert f"can't enforce {part};" in message
    assert refusal(policy, {}) is not None  # no parts known: nothing is assumed


# --- a named endpoint (T84) -----------------------------------------------------------

ENDPOINT = CustomEndpoint(
    name="local-llm",
    label="Llama swap",
    base_url="http://127.0.0.1:11434/v1",
    key="sk-endpoint-secret-0123",  # a fake value the tests look for
)


def without_endpoint(argv: list[str]) -> list[str]:
    """``argv`` without its provider and model arguments, each flag with its value."""
    dropped = ("model_provider", "model_context_window")
    out: list[str] = []
    skip = False
    for index, arg in enumerate(argv):
        if skip:
            skip = False
            continue
        nxt = argv[index + 1] if index + 1 < len(argv) else ""
        if arg == "--model" or (arg == "-c" and nxt.startswith(dropped)):
            skip = True
            continue
        out.append(arg)
    return out


@pytest.mark.parametrize(
    ("value", "escaped"),
    [
        ('a"b', '"a\\"b"'),
        ("a\\b", '"a\\\\b"'),
        ("a\nb", '"a\\nb"'),
        ("a\x01b\x7f", '"a\\u0001b\\u007F"'),
        ("\t\r\b\f", '"\\t\\r\\b\\f"'),
        ("plain ü", '"plain ü"'),
    ],
)
def test_toml_string_escapes_to_the_basic_string_rules(value: str, escaped: str) -> None:
    assert toml_string(value) == escaped
    assert tomllib.loads(f"k={escaped}")["k"] == value


def test_an_endpoint_adds_the_provider_overrides_and_the_model(policy: AgentPolicy) -> None:
    argv = build_argv(["codex"], policy, model="qwythos-coder", endpoint=ENDPOINT)
    overrides = [argv[i + 1] for i, arg in enumerate(argv) if arg == "-c"]
    table = "model_providers.spoolhq_local-llm"
    for wanted in (
        'model_provider="spoolhq_local-llm"',
        f'{table}.name="Llama swap"',
        f'{table}.base_url="http://127.0.0.1:11434/v1"',
        f'{table}.env_key="SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM"',
        f'{table}.wire_api="responses"',
    ):
        assert wanted in overrides
    assert argv[argv.index("--model") + 1] == "qwythos-coder"
    assert ENDPOINT.key not in " ".join(argv)
    assert not [arg for arg in argv if "model_context_window" in arg]
    # Each override parses as TOML on its own, as Codex reads it.
    for override in overrides:
        tomllib.loads(override)


def test_a_name_without_a_label_names_the_provider(policy: AgentPolicy) -> None:
    argv = build_argv(["codex"], policy, endpoint=dataclasses.replace(ENDPOINT, label=None))
    assert 'model_providers.spoolhq_local-llm.name="local-llm"' in argv


def test_a_value_that_would_open_another_key_stays_one_string(policy: AgentPolicy) -> None:
    hostile = dataclasses.replace(ENDPOINT, label='x"\napproval_policy="on-request')
    argv = build_argv(["codex"], policy, endpoint=hostile)
    [override] = [arg for arg in argv if arg.startswith("model_providers.spoolhq_local-llm.name=")]
    parsed = tomllib.loads(override)
    assert parsed == {"model_providers": {"spoolhq_local-llm": {"name": hostile.label}}}


def test_the_context_window_is_passed_only_when_set(policy: AgentPolicy) -> None:
    sized = dataclasses.replace(ENDPOINT, context_window=24576)
    assert "model_context_window=24576" in build_argv(["codex"], policy, endpoint=sized)
    plain = build_argv(["codex"], policy, endpoint=ENDPOINT)
    assert not [a for a in plain if a.startswith("model_context_window")]


@pytest.mark.parametrize("read_only", [False, True])
def test_sandbox_and_approval_flags_are_byte_identical_with_an_endpoint(
    policy: AgentPolicy, worktree: Path, home: Path, read_only: bool
) -> None:
    if read_only:
        policy = AgentPolicy.read_only_for(worktree, home, role="reviewer")
    plain = build_argv(["/usr/bin/codex"], policy, model="gpt-5.5")
    sized = dataclasses.replace(ENDPOINT, context_window=8192)
    custom = build_argv(["/usr/bin/codex"], policy, model="qwythos-coder", endpoint=sized)
    assert without_endpoint(custom) == without_endpoint(plain)
    assert len(custom) == len(plain) + 2 * 6  # five provider overrides and the window


def test_an_endpoint_wins_over_a_base_url(policy: AgentPolicy) -> None:
    argv = build_argv(["codex"], policy, base_url="http://localhost:1/v1", endpoint=ENDPOINT)
    assert 'model_provider="spoolhq"' not in argv
    assert 'model_provider="spoolhq_local-llm"' in argv


def test_cloud_logins_are_denied(policy: AgentPolicy) -> None:
    text = " ".join(build_argv(["codex"], policy))
    for name in ("~/.config/gcloud", "~/.azure", "~/.okta", "~/.vault-token", "~/.terraformrc"):
        assert f'{json.dumps(name)}="deny"' in text
    assert '"~/.terraform.d/credentials.tfrc.json"="deny"' in text

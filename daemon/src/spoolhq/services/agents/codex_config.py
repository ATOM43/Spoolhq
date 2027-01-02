"""Codex CLI's configuration for one run: the command line, the permission profile, the
environment, and which policy parts Codex can enforce.

Everything goes through ``codex exec`` flags and ``-c key=value`` overrides; the user's
``~/.codex/config.toml`` is not loaded (``--ignore-user-config``) and nothing is written
to it. Checked against the Codex CLI 0.166.0 docs; see ``docs/agents.md`` and DECISIONS.
"""

import dataclasses
import os
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from spoolhq.core.agent_policy import allowed_env
from spoolhq.core.denied_paths import denials_except
from spoolhq.services.agents.endpoint import CustomEndpoint, token_var
from spoolhq.services.agents.model import AgentPolicy

BACKEND_NAME = "codex-cli"


def reads_with_shell(backend: str) -> bool:
    """Whether ``backend``'s agent reads files only by running shell commands: Codex has no
    Read, Glob or Grep tools, so a read-only Codex agent reads with ``cat`` and ``rg``."""
    return backend == BACKEND_NAME


PROFILE = "spoolhq"
"""The permission profile SpoolHQ defines for each run (``-c permissions.spoolhq=…``)."""
PROVIDER = "spoolhq"
"""The model provider SpoolHQ defines for a custom endpoint."""
ENV_EXTRA = frozenset({"CODEX_HOME", "CODEX_CA_CERTIFICATE"})
"""Variables Codex documents that it reads, passed on when the daemon has them."""
ENV_SET = {
    # pnpm 10 would otherwise try to install from the network before each `pnpm run`;
    # the deps come from the gates' install.
    "npm_config_verify_deps_before_run": "false",
}
EXTRA_FEATURES_OFF = (
    "view_image",
    "browser_use",
    "browser_use_external",
    "browser_use_full_cdp_access",
    "computer_use",
    "in_app_browser",
    "remote_plugin",
    "skill_mcp_dependency_install",
    "tool_suggest",
)
"""Features found on in real Codex 0.166.0 (``codex features list``) that the run must not use."""
CODEX_PATHS = ("~/.codex",)
"""Codex's own login and state: the agent's commands may not read them."""

# The policy parts, in the order a refusal names the first one missing.
WRITES = "writes confined to the worktree"
READ_ONLY = "read-only"
APPROVALS = "approvals never asked"
NETWORK = "network off"
DENIED_READS = "denied reads"
SANDBOXED = "commands only inside the sandbox"
ROLES = ("planner", "implementer", "reviewer")


def required_parts(read_only: bool) -> tuple[str, ...]:
    return (READ_ONLY if read_only else WRITES, APPROVALS, NETWORK, DENIED_READS, SANDBOXED)


def policy_parts(*, sandbox: bool, denied_reads: bool) -> dict[str, dict[str, bool]]:
    """Role -> part -> whether Codex enforces it here.

    ``sandbox``: the OS sandbox runs Codex's permission profile (bubblewrap on Linux,
    Seatbelt on macOS). ``denied_reads``: its deny rules can be relied on here. Commands run
    only inside the sandbox when that sandbox works, with its denied reads.
    """
    enforced = {
        WRITES: sandbox,
        READ_ONLY: sandbox,
        APPROVALS: True,  # approval_policy="never"
        NETWORK: sandbox,
        DENIED_READS: sandbox and denied_reads,
    }
    enforced[SANDBOXED] = sandbox and denied_reads
    return {
        role: {part: enforced[part] for part in required_parts(role != "implementer")}
        for role in ROLES
    }


def refusal(
    policy: AgentPolicy, parts: Mapping[str, Mapping[str, bool]], backend: str = BACKEND_NAME
) -> str | None:
    """Why ``policy`` can't run on ``backend`` here, naming the first part it can't enforce."""
    enforced = parts.get(policy.role, {})
    for part in required_parts(policy.read_only):
        if not enforced.get(part, False):
            return (
                f"backend '{backend}' can't enforce {part}; "
                f"choose another backend for the {policy.role} role"
            )
    return None


SHARED_TEMP = ("/tmp", "/var/tmp")  # noqa: S108 - folders to refuse, never written to


def temp_folders(env: Mapping[str, str]) -> list[str]:
    """The shared temp folders Codex's ``:workspace`` profile lets the agent write in."""
    found = [*SHARED_TEMP, *filter(None, [env.get("TMPDIR")]), tempfile.gettempdir()]
    return list(dict.fromkeys(found))


def temp_worktree_refusal(worktree: Path, env: Mapping[str, str]) -> str | None:
    """Why Codex can't run in ``worktree`` (inside a shared temp folder), or None.

    Both sides are resolved, so a symlink into a temp folder (or macOS's ``/tmp`` →
    ``/private/tmp``) counts.
    """
    real = worktree.resolve()
    for folder in temp_folders(env):
        if real.is_relative_to(Path(folder).resolve()):
            return (
                f"backend '{BACKEND_NAME}' can't run in a worktree under {folder}: its sandbox "
                "can write anywhere there; set worktrees_dir outside temp folders"
            )
    return None


def install_dir(codex_exe: str) -> Path:
    """The folder Codex's binary ships in: the parent of its ``bin/`` (a standalone
    release, ``~/.codex/packages/standalone/releases/<version>``), else its own folder."""
    exe = Path(os.path.realpath(codex_exe))
    return exe.parent.parent if exe.parent.name == "bin" else exe.parent


def with_codex_home(
    policy: AgentPolicy, env: Mapping[str, str], *, home: Path, codex_exe: str
) -> AgentPolicy:
    """``policy`` that also denies Codex's own folder (``~/.codex`` and ``CODEX_HOME``).

    The standalone installer puts Codex itself under ``~/.codex/packages``, and Codex
    runs its own binary again inside the sandbox, so then everything in the folder is
    denied except the path down to the installed release (binaries only, no secrets).
    """
    install = install_dir(codex_exe)
    extra: list[str] = []
    for raw in [*CODEX_PATHS, *filter(None, [env.get("CODEX_HOME")])]:
        folder = (home / raw[2:] if raw.startswith("~/") else Path(raw)).resolve()
        inside = install.is_relative_to(folder) and install != folder
        extra += denials_except(folder, install) if inside else [raw]
    denied = [path for path in dict.fromkeys(extra) if path not in policy.denied_read_paths]
    return dataclasses.replace(policy, denied_read_paths=(*policy.denied_read_paths, *denied))


TOML_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


def toml_string(value: str) -> str:
    """``value`` as a TOML basic string: ``"`` and ``\\`` escaped, the named escapes for
    \\b \\t \\n \\f \\r, and ``\\uXXXX`` for every other control character and DEL,
    which TOML forbids unescaped. ``-c key=value`` parses ``value`` as TOML, so this is
    the one way a stored or typed string reaches a Codex override (T84)."""
    out = []
    for char in value:
        if char in TOML_ESCAPES:
            out.append(TOML_ESCAPES[char])
        elif ord(char) < 0x20 or ord(char) == 0x7F:
            out.append(f"\\u{ord(char):04X}")
        else:
            out.append(char)
    return '"' + "".join(out) + '"'


def uses_network_proxy(policy: AgentPolicy, platform: str) -> bool:
    """Whether a writing role's commands get Codex's managed network proxy instead of its
    seccomp network filter: on Linux only (T75). The filter refuses ``sendto`` on every
    socket, an AF_UNIX socketpair included, and asyncio drops that error when it wakes
    its loop from another thread, so Starlette's ``TestClient`` hung forever. The proxy
    keeps the commands in a private network namespace and refuses every domain."""
    return platform.startswith("linux") and not policy.read_only


NETWORK_OFF = "network={enabled=false}"
NETWORK_PROXIED = "network={enabled=true}"
"""Only with ``features.network_proxy=true``: no route out but Codex's proxy, which
allows no domain (none is configured), and a loopback of the namespace's own."""


def permission_profile(
    policy: AgentPolicy, install: Path | None = None, *, network_proxy: bool = False
) -> str:
    """The profile as a TOML inline table, for ``-c permissions.spoolhq=…``.

    Writing: Codex's ``:workspace`` (writes to the workspace roots and temp folders, the
    worktree's ``.git`` read-only). Read-only: no writes, and reads only in the worktree
    and Codex's ``:minimal`` runtime paths. Both: every denied path ``deny`` (no reads,
    no writes) and no network for the agent's commands: off, or with ``network_proxy``
    routed only to a proxy that refuses everything (``uses_network_proxy``). ``install``
    is Codex's own folder, readable in a read-only profile so Codex can start its
    sandbox helper.
    """
    entries = [f'{toml_string(path)}="deny"' for path in policy.denied_read_paths]
    if policy.scratch_dir is not None and not policy.read_only:
        entries.append(f'{toml_string(str(policy.scratch_dir))}="write"')
    head = ""
    if policy.read_only:
        confined = ['":root"="deny"', '":minimal"="read"', '":workspace_roots"={"."="read"}']
        if install is not None:
            confined.append(f'{toml_string(str(install))}="read"')
        entries = [*confined, *entries]
    else:
        head = 'extends=":workspace",'
    network = NETWORK_PROXIED if network_proxy else NETWORK_OFF
    return f"{{{head}filesystem={{{','.join(entries)}}},{network}}}"


def build_argv(
    codex_cmd: Sequence[str],
    policy: AgentPolicy,
    *,
    model: str | None = None,
    effort: str | None = None,
    base_url: str | None = None,
    endpoint: CustomEndpoint | None = None,
    network_proxy: bool = False,
) -> list[str]:
    """The full ``codex exec`` command line; the prompt comes from stdin (``-``). A named
    ``endpoint`` (T84) wins over ``base_url`` and adds only provider overrides: the
    sandbox and approval ones are the same either way. ``network_proxy``: see
    ``uses_network_proxy``."""
    install = install_dir(codex_cmd[0]) if codex_cmd and Path(codex_cmd[0]).is_absolute() else None
    overrides = [
        'approval_policy="never"',
        f"default_permissions={toml_string(PROFILE)}",
        f"permissions.{PROFILE}={permission_profile(policy, install, network_proxy=network_proxy)}",
        *(["features.network_proxy=true"] if network_proxy else []),
        'web_search="disabled"',
        "features.apps=false",
        "features.plugins=false",
        "features.hooks=false",
        "features.multi_agent=false",
        "features.memories=false",
        # On by default in 0.166.0 and reaching outside the profile: browser, computer use,
        # plugin and dependency installs.
        *(f"features.{name}=false" for name in EXTRA_FEATURES_OFF),
        "allow_login_shell=false",
        # Drop variables named like KEY, SECRET or TOKEN from the agent's commands.
        "shell_environment_policy.ignore_default_excludes=false",
        'history.persistence="none"',
        "check_for_update_on_startup=false",
        # The repo's .codex/ (config, hooks, rules) loads only in a trusted project; trust in
        # a system config (even for the main repo) loses to this for the worktree (T42).
        f'projects={{{toml_string(str(policy.worktree))}={{trust_level="untrusted"}}}}',
    ]
    if effort is not None:
        overrides.append(f"model_reasoning_effort={toml_string(effort)}")
    if endpoint is not None:
        overrides += endpoint_overrides(endpoint)
    elif base_url is not None:
        provider = (
            f'{{name="SpoolHQ endpoint",base_url={toml_string(base_url)},'
            f"env_key={toml_string(token_var(BACKEND_NAME))}}}"
        )
        overrides += [
            f"model_provider={toml_string(PROVIDER)}",
            f"model_providers.{PROVIDER}={provider}",
        ]
    argv = [
        *codex_cmd,
        "exec",
        "--json",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        # An override this Codex doesn't know stops the run instead of being ignored.
        "--strict-config",
        "--cd",
        str(policy.worktree),
    ]
    if model is not None:
        argv += ["--model", model]
    # One flag each, joined with "=": a bare --image would also take the final "-".
    argv += [f"--image={path}" for path in policy.images]
    for override in overrides:
        argv += ["-c", override]
    return [*argv, "-"]


def endpoint_overrides(endpoint: CustomEndpoint) -> list[str]:
    """``model_provider`` and ``model_providers.spoolhq_<name>.*`` for a named endpoint,
    each value a TOML string; and ``model_context_window`` only when one is set, so Codex
    is never handed a guess. Codex accepts ``wire_api = "responses"`` only."""
    table = f"model_providers.{endpoint.provider}"
    found = [
        f"model_provider={toml_string(endpoint.provider)}",
        f"{table}.name={toml_string(endpoint.label or endpoint.name)}",
        f"{table}.base_url={toml_string(endpoint.base_url)}",
        f"{table}.env_key={toml_string(endpoint.key_var)}",
        f"{table}.wire_api={toml_string('responses')}",
    ]
    if endpoint.context_window is not None:
        found.append(f"model_context_window={int(endpoint.context_window)}")
    return found


def child_env(
    parent: Mapping[str, str], *, platform: str, endpoint_token: str | None = None
) -> dict[str, str]:
    """The only environment the ``codex`` process gets: the allowlist, Codex's own
    documented variables, ENV_SET and, with a custom endpoint, SpoolHQ's token under the
    name the provider's ``env_key`` gives."""
    env = allowed_env(parent, platform=platform, extra=ENV_EXTRA)
    env.update(ENV_SET)
    if endpoint_token is not None:
        env[token_var(BACKEND_NAME)] = endpoint_token
    return env

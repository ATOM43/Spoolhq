"""The Codex CLI adapter: drives the user's own ``codex`` in ``codex exec --json`` mode.

As with Claude Code, SpoolHQ does not enforce the policy itself: it hands Codex a
per-run permission profile and overrides (``codex_config``), refuses up front any part
Codex can't enforce on this machine, and stops the run if the stream shows the
configuration didn't hold (``CodexStreamParser``). The prompt goes to stdin only; every
process call is an argument list. See ``docs/agents.md``.
"""

import dataclasses
import json
import os
import shutil
import sys
import threading
import tomllib
from collections.abc import Callable, Sequence
from pathlib import Path

from spoolhq.services.agents.claude_cli import format_version, parse_version
from spoolhq.services.agents.claude_config import check_worktree
from spoolhq.services.agents.codex_config import (
    BACKEND_NAME,
    PROFILE,
    build_argv,
    child_env,
    policy_parts,
    refusal,
    temp_worktree_refusal,
    uses_network_proxy,
    with_codex_home,
)
from spoolhq.services.agents.codex_stream import NO_COMMAND, SPOOLHQ_NOTE, CodexStreamParser
from spoolhq.services.agents.egress import check as egress_check
from spoolhq.services.agents.egress import sandbox_argv, self_command
from spoolhq.services.agents.endpoint import CustomEndpoint, endpoint_token, missing_token
from spoolhq.services.agents.images import prompt_with_images
from spoolhq.services.agents.login import Probed, probe, unchecked
from spoolhq.services.agents.model import (
    AgentEvent,
    AgentPolicy,
    BackendInfo,
    Billing,
    Budget,
    Outcome,
    RunResult,
    ToolResult,
    no_model,
)
from spoolhq.services.agents.process import Session
from spoolhq.services.agents.runner import (
    BackendUnavailableError,
    EventCallback,
    RawCallback,
    UnsafeSandboxError,
)

MIN_VERSION = (0, 166, 0)
"""The version whose docs the flags and overrides were checked against."""
SYSTEM_CONFIG = Path("/etc/codex/config.toml")
INSTALL_HINT = (
    "Codex CLI is not installed; install it (https://learn.chatgpt.com/docs/codex/cli), "
    "then log in with: codex login"
)
LOGIN_HINT = "Codex CLI is not logged in; run: codex login"
NOT_LOGGED_IN = "not logged in"
"""What ``codex login status`` prints, in lower case, with exit 1."""
LINUX_PACKAGES_REASON = (
    "Codex's sandbox needs bubblewrap on PATH; install it (Fedora: sudo dnf install "
    "bubblewrap; Debian/Ubuntu: sudo apt install bubblewrap)"
)
WINDOWS_REASON = (
    "Codex's deny rules for credential files depend on a Windows sandbox setup SpoolHQ "
    "can't check; run SpoolHQ inside WSL2 to use this backend"
)

Which = Callable[[str], str | None]


def login_method(text: str) -> str:
    """The method in ``codex login status``'s output (``Logged in using ChatGPT``)."""
    lowered = text.lower()
    if "chatgpt" in lowered:
        return "chatgpt"
    if "api key" in lowered:
        return "api_key"
    return "unknown"


def billing_for(method: str | None) -> Billing:
    if method == "chatgpt":
        return "subscription"
    if method == "api_key":
        return "api"
    return "unknown"


def legacy_sandbox(config: Path) -> str | None:
    """Why ``config`` (the system config) would switch the permission profile off: Codex
    uses the older sandbox settings when any loaded config sets them."""
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return f"cannot read {config} ({type(exc).__name__}), which may change Codex's sandbox"
    for key in ("sandbox_mode", "sandbox_workspace_write"):
        if key in data:
            return f"{config} sets {key}, which turns off the permission profile SpoolHQ uses"
    return None


class CodexCliRunner:
    """``AgentRunner`` for the ``codex`` CLI (Codex CLI 0.166.0 or newer).

    ``base_url`` and ``model`` come from ``agents.backends`` in ``project.yaml``: a custom
    endpoint becomes a per-run model provider with SpoolHQ's own token. ``endpoint`` is
    one the project names (T84), already resolved, which wins over ``base_url``: its key
    goes into the child's environment only. ``codex_cmd``,
    ``platform``, ``which``, ``home`` and ``system_config`` are injectable for tests only,
    and so is ``allow_temp_worktree`` (tests' worktrees live in temp folders), which
    ``make_runner`` never sets: a worktree under a shared temp folder is refused. So is
    ``egress_probe``, the command the egress check runs in the sandbox (``spool
    egress-probe`` otherwise).
    """

    name = BACKEND_NAME

    def __init__(
        self,
        codex_cmd: Sequence[str] | None = None,
        platform: str = sys.platform,
        which: Which = shutil.which,
        home: Path | None = None,
        system_config: Path = SYSTEM_CONFIG,
        *,
        base_url: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        endpoint: CustomEndpoint | None = None,
        allow_temp_worktree: bool = False,
        egress_probe: Sequence[str] | None = None,
    ) -> None:
        self.base_url = base_url
        self.endpoint = endpoint
        self._allow_temp_worktree = allow_temp_worktree
        self.model = model
        self.effort = effort
        self._codex_cmd = tuple(codex_cmd) if codex_cmd is not None else None
        self._platform = platform
        self._which = which
        self._home = home if home is not None else Path.home()
        self._system_config = system_config
        self._egress_probe = tuple(egress_probe) if egress_probe is not None else None

    # --- detection ------------------------------------------------------------------

    def _command(self) -> tuple[str, ...] | None:
        if self._codex_cmd is not None:
            return self._codex_cmd
        found = self._which("codex")
        return (found,) if found else None

    def _probe(self, argv: Sequence[str], *, stderr: bool = True) -> Probed | None:
        probed = probe(argv, self._env())
        if probed is None or not stderr:
            return probed
        return probed._replace(stdout=probed.stdout + probed.stderr, stderr="")

    def _sandbox_reason(self) -> tuple[str | None, bool]:
        """(why the OS sandbox can't run Codex's profile here, whether deny rules hold)."""
        if self._platform == "win32":
            return None, False
        if self._platform.startswith("linux"):
            if self._which("bwrap") is None:
                return LINUX_PACKAGES_REASON, True
        elif self._platform != "darwin":
            return f"Codex's sandbox is not available on {self._platform}", True
        return legacy_sandbox(self._system_config), True

    def detect(self) -> BackendInfo:
        """Whether ``codex`` is installed, logged in, and which policy parts it enforces."""
        cmd = self._command()
        probed = None if cmd is None else self._probe([*cmd, "--version"])
        if cmd is None or probed is None or probed[0] != 0:
            return BackendInfo(
                name=self.name,
                installed=False,
                version=None,
                logged_in=False,
                auth_method=None,
                billing="unknown",
                policy_enforceable=False,
                reason=INSTALL_HINT,
            )
        parsed = parse_version(probed[1])
        version = format_version(parsed) if parsed else probed[1].strip() or None

        method: str | None
        problem: str | None = None
        if self.endpoint is not None:  # resolved with its key, or it would be refused
            logged_in, method, login_hint = True, "endpoint key", LOGIN_HINT
        elif self.base_url is not None:
            # A custom endpoint gets SpoolHQ's token, never the user's login.
            logged_in, method = self._token() is not None, "endpoint token"
            login_hint = missing_token(self.name, self.base_url)
        else:
            status = self._probe([*cmd, "login", "status"])
            logged_in = status is not None and status[0] == 0
            method = login_method(status[1]) if status is not None and logged_in else None
            login_hint = LOGIN_HINT
            if not logged_in and (status is None or NOT_LOGGED_IN not in status.stdout.lower()):
                login_hint = problem = unchecked("Codex CLI", status)

        parts: dict[str, dict[str, bool]] = {}
        reason: str | None
        if parsed is None or parsed < MIN_VERSION:
            reason = (
                f"Codex CLI {version} is too old; SpoolHQ needs "
                f"{format_version(MIN_VERSION)} or newer (run: codex update)"
            )
        else:
            reason, deny_rules = self._sandbox_reason()
            parts = policy_parts(sandbox=reason is None, denied_reads=deny_rules)
            if reason is None and not deny_rules:
                reason = WINDOWS_REASON
        enforceable = reason is None
        if reason is None and not logged_in:
            reason = login_hint
        return BackendInfo(
            name=self.name,
            installed=True,
            version=version,
            logged_in=logged_in,
            auth_method=method,
            billing=billing_for(method) if logged_in else "unknown",
            policy_enforceable=enforceable,
            reason=reason,
            policy_parts=parts,
            path=cmd[0],
            login_problem=problem,
        )

    def list_models(self) -> tuple[str, ...] | None:
        """The models this login may use, as Codex's own picker lists them; None when
        Codex can't say. ``codex debug models`` refreshes the catalog for the account
        (a ChatGPT login lists fewer than the catalog bundled with the binary)."""
        cmd = self._command()
        probed = None if cmd is None else self._probe([*cmd, "debug", "models"], stderr=False)
        if probed is None or probed[0] != 0:
            return None
        try:
            entries = json.loads(probed[1])["models"]
            return tuple(
                entry["slug"]
                for entry in entries
                if entry.get("visibility") == "list" and isinstance(entry.get("slug"), str)
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            return None

    def _token(self) -> str | None:
        return None if self.base_url is None else endpoint_token(self.name, self.base_url)

    def _env(self) -> dict[str, str]:
        # The real OS, not the injected platform: the process runs here.
        return child_env(os.environ, platform=sys.platform, endpoint_token=self._token())

    def worktree_refusal(self, worktree: Path) -> str | None:
        """Why no run may work in ``worktree`` (it is under a shared temp folder), or None."""
        if self._allow_temp_worktree:
            return None
        return temp_worktree_refusal(worktree, self._env())

    # --- running --------------------------------------------------------------------

    def run(
        self,
        prompt: str,
        policy: AgentPolicy,
        budget: Budget,
        *,
        model: str | None = None,
        on_event: EventCallback,
        on_raw: RawCallback | None = None,
        cancel: threading.Event,
    ) -> RunResult:
        prompt = prompt_with_images(prompt, policy, self._home, attached=True)
        info = self.detect()
        cmd = self._command()
        if cmd is None or not (info.installed and info.logged_in) or not info.policy_parts:
            raise BackendUnavailableError(info.reason or "Codex CLI is not available")
        refused = refusal(policy, info.policy_parts)
        if refused is not None:
            raise BackendUnavailableError(refused)
        env = {**self._env(), **policy.tool_env()}
        if self.endpoint is not None:
            env[self.endpoint.key_var] = self.endpoint.key
        in_temp = self.worktree_refusal(policy.worktree)
        if in_temp is not None:
            raise BackendUnavailableError(in_temp)
        policy = with_codex_home(policy, env, home=self._home, codex_exe=cmd[0])
        check_worktree(policy, self._home)
        model = model or self.model
        parser = CodexStreamParser(
            policy.worktree,
            read_only=policy.read_only,
            model=model or "",
            backend_version=info.version or "",
            effort=self.effort,
        )
        if model is None:  # --ignore-user-config: never fall back to the CLI's default
            return parser.finish(Outcome.ERROR, no_model(BACKEND_NAME))
        argv = build_argv(
            cmd,
            policy,
            model=model,
            effort=self.effort,
            base_url=self.base_url,
            endpoint=self.endpoint,
            network_proxy=uses_network_proxy(policy, self._platform),
        )
        if not policy.read_only:  # the writing profile: check no network gets out (T75)
            egress = self._egress_probe or self_command()
            check_argv = sandbox_argv(argv, cmd, policy.worktree, egress, PROFILE)
            leaked = egress_check(check_argv, policy.worktree, env, self._platform)
            if leaked is not None:
                raise UnsafeSandboxError(leaked)
        session = Session(argv, policy.worktree, env, prompt, label="Codex CLI")

        def noted(event: AgentEvent) -> None:
            on_event(event)
            # The raw stream is a reviewer's only record: say there what Codex didn't.
            if on_raw is not None and isinstance(event, ToolResult) and event.text == NO_COMMAND:
                on_raw({"type": SPOOLHQ_NOTE, "item_id": event.id, "text": NO_COMMAND})

        try:
            result = session.drive(parser, budget, noted, on_raw, cancel)
        finally:
            session.close()
        if self.endpoint is None:
            return result
        # Codex's own errors could quote what it was given; the key never leaves.
        redact = self.endpoint.redact
        error = None if result.error is None else redact(result.error)
        return dataclasses.replace(result, summary=redact(result.summary), error=error)

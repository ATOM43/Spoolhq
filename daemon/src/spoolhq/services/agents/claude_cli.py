"""The Claude Code adapter: drives the user's own ``claude`` CLI in headless mode.

SpoolHQ does not enforce the policy itself; it builds Claude Code's configuration
(``claude_config``: ``build_argv``, ``sandbox_settings``, ``child_env``), checks that it
took effect (the ``init`` message, through ``ClaudeStreamParser``) and stops the run if
it didn't. The four layers are described in ``docs/agents.md``. Every process call is
an argument list; the prompt goes to stdin only.
"""

import dataclasses
import json
import os
import re
import shutil
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from spoolhq.services.agents.claude_config import (
    API_KEY_VAR,
    OAUTH_TOKEN_VAR,
    build_argv,
    check_worktree,
    child_env,
    existing_stubs,
    remove_new_stubs,
    requested_tools,
    with_config_dir,
)
from spoolhq.services.agents.claude_stream import (
    BACKEND_NAME,
    ClaudeStreamParser,
)
from spoolhq.services.agents.endpoint import REDACTED, endpoint_token, missing_token
from spoolhq.services.agents.images import prompt_with_images
from spoolhq.services.agents.login import Probed, probe, unchecked
from spoolhq.services.agents.model import (
    AgentPolicy,
    BackendInfo,
    Billing,
    Budget,
    LoginSource,
    Outcome,
    RunResult,
    no_model,
)
from spoolhq.services.agents.process import Session
from spoolhq.services.agents.runner import (
    BackendUnavailableError,
    EventCallback,
    RawCallback,
)

MIN_VERSION = (2, 1, 259)
MAX_PROMPT_BYTES = 10 * 1024 * 1024

SUBSCRIPTION_METHODS = frozenset({"claude.ai", "oauth_token"})
API_METHODS = frozenset({"api_key", "api_key_helper"})
INSTALL_HINT = (
    "Claude Code is not installed; install it (https://code.claude.com/docs/en/setup), "
    "then log in with: claude auth login"
)
LOGIN_HINT = (
    "Claude Code is not logged in; run: claude auth login, or start SpoolHQ with "
    f"{OAUTH_TOKEN_VAR} (made by: claude setup-token) or {API_KEY_VAR} set"
)
NO_TOKEN_NOTE = (
    f" (SpoolHQ's daemon doesn't have {OAUTH_TOKEN_VAR}; "
    "one set only in your shell doesn't reach it)"
)
EXPIRED_HINT = "Claude Code's login expired; run: claude auth login"
WINDOWS_REASON = (
    "Claude Code's Bash sandbox is not available on native Windows; "
    "run SpoolHQ inside WSL2 to use this backend"
)
LINUX_PACKAGES_REASON = (
    "Claude Code's Bash sandbox needs bubblewrap and socat; install them "
    "(Fedora: sudo dnf install bubblewrap socat; Debian/Ubuntu: sudo apt install "
    "bubblewrap socat)"
)
_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")

Which = Callable[[str], str | None]


def format_version(version: tuple[int, int, int]) -> str:
    return ".".join(str(part) for part in version)


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = _VERSION_RE.search(text)
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def platform_reason(platform: str, which: Which) -> str | None:
    """Why Claude Code's Bash sandbox can't run on ``platform``, or None."""
    if platform == "win32":
        return WINDOWS_REASON
    if platform.startswith("linux"):
        if which("bwrap") is None or which("socat") is None:
            return LINUX_PACKAGES_REASON
        return None
    if platform == "darwin":
        return None
    return f"Claude Code's Bash sandbox is not available on {platform}"


def billing_for(auth_method: str | None) -> Billing:
    if auth_method in SUBSCRIPTION_METHODS:
        return "subscription"
    if auth_method in API_METHODS:
        return "api"
    return "unknown"


class AuthStatus(NamedTuple):
    logged_in: bool
    method: str | None
    problem: str | None = None
    """The login expired or couldn't be checked; None when Claude Code gave a plain answer."""

    @property
    def none(self) -> bool:
        """Claude Code itself said there is no login."""
        return not self.logged_in and self.problem is None


def expired(expires_at: object) -> bool:
    """Whether ``loginExpiresAt`` has passed: Claude Code 2.1.358 still says ``loggedIn``."""
    if not isinstance(expires_at, str):
        return False
    try:
        when = datetime.fromisoformat(expires_at)
    except ValueError:
        return False
    return (when if when.tzinfo else when.replace(tzinfo=UTC)) <= datetime.now(UTC)


class ClaudeCliRunner:
    """``AgentRunner`` for the ``claude`` CLI (Claude Code 2.1.259 or newer).

    ``base_url`` (a custom endpoint, as ``ANTHROPIC_BASE_URL`` in the child's
    environment) and ``model`` (``--model``, unless ``run`` is given one) come from
    ``agents.backends`` in ``project.yaml``, ``effort`` (``--effort``) from the role; none
    touches the user's own config. A run
    with no model at all ends as an error before Claude Code starts (T81).
    ``claude_cmd``, ``platform``, ``which`` and ``home`` (the user's home folder) are
    injectable for tests only. ``platform`` decides the sandbox rules ``detect``
    applies; the environment and process handling always follow the real OS.
    """

    name = BACKEND_NAME

    def __init__(
        self,
        claude_cmd: Sequence[str] | None = None,
        platform: str = sys.platform,
        which: Which = shutil.which,
        home: Path | None = None,
        *,
        base_url: str | None = None,
        model: str | None = None,
        effort: str | None = None,
    ) -> None:
        self.base_url = base_url
        self.model = model
        self.effort = effort
        self._claude_cmd = tuple(claude_cmd) if claude_cmd is not None else None
        self._platform = platform
        self._which = which
        self._home = home if home is not None else Path.home()

    # --- detection ------------------------------------------------------------------

    def _command(self) -> tuple[str, ...] | None:
        if self._claude_cmd is not None:
            return self._claude_cmd
        found = self._which("claude")
        return (found,) if found else None

    def _probe(self, argv: Sequence[str], env: Mapping[str, str]) -> Probed | None:
        return probe(argv, env)

    def _auth_status(self, cmd: Sequence[str], env: Mapping[str, str]) -> AuthStatus:
        probed = self._probe([*cmd, "auth", "status"], env)
        failed = AuthStatus(False, None, unchecked("Claude Code", probed, env.get(OAUTH_TOKEN_VAR)))
        if probed is None or probed.returncode is None:
            return failed
        try:
            data = json.loads(probed.stdout)
        except ValueError:
            return failed
        logged_in = data.get("loggedIn") if isinstance(data, dict) else None
        if not isinstance(logged_in, bool) or (logged_in and probed.returncode != 0):
            return failed
        method = data.get("authMethod")
        method = method if isinstance(method, str) else None
        if expired(data.get("loginExpiresAt")):
            return AuthStatus(False, method, EXPIRED_HINT)
        return AuthStatus(logged_in and method != "none", method)

    def _login(self, cmd: Sequence[str]) -> tuple[AuthStatus, LoginSource | None]:
        """The login a run would use and where it comes from. The saved login wins; the
        next one is only asked for when Claude Code said there is none."""
        source: LoginSource = "saved"
        status = self._auth_status(cmd, self._env("subscription"))
        if status.none and os.environ.get(OAUTH_TOKEN_VAR):
            status = self._auth_status(cmd, self._env("subscription", oauth_token=True))
            if status.method == "oauth_token":
                source = "oauth_token"
        if status.none and os.environ.get(API_KEY_VAR):
            status, source = self._auth_status(cmd, self._env("api")), "api_key"
        return status, source if status.logged_in else None

    def detect(self) -> BackendInfo:
        """Whether ``claude`` is installed, logged in and can enforce the policy."""
        cmd = self._command()
        probed = None if cmd is None else self._probe([*cmd, "--version"], self._env("unknown"))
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

        login_hint = LOGIN_HINT
        method: str | None
        problem: str | None = None
        source: LoginSource | None = None
        if self.base_url is not None:
            # A custom endpoint gets SpoolHQ's token, never the user's login.
            logged_in, method = self._token() is not None, "endpoint token"
            login_hint = missing_token(self.name, self.base_url)
        else:
            (logged_in, method, problem), source = self._login(cmd)
            if problem is not None:
                login_hint = problem
            elif not os.environ.get(OAUTH_TOKEN_VAR):
                login_hint += NO_TOKEN_NOTE

        reason: str | None
        if parsed is None:
            reason = (
                f"cannot read Claude Code's version from {version!r}; SpoolHQ needs "
                f"{format_version(MIN_VERSION)} or newer (run: claude update)"
            )
        elif parsed < MIN_VERSION:
            reason = (
                f"Claude Code {version} is too old; SpoolHQ needs "
                f"{format_version(MIN_VERSION)} or newer (run: claude update)"
            )
        else:
            reason = platform_reason(self._platform, self._which)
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
            path=cmd[0],
            login_source=source,
            login_problem=problem,
        )

    def _token(self) -> str | None:
        return None if self.base_url is None else endpoint_token(self.name, self.base_url)

    def _env(self, billing: Billing, *, oauth_token: bool = False) -> dict[str, str]:
        # The real OS, not the injected platform: the process runs here.
        return child_env(
            os.environ,
            billing=billing,
            platform=sys.platform,
            base_url=self.base_url,
            endpoint_token=self._token(),
            oauth_token=oauth_token,
        )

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
        prompt = prompt_with_images(prompt, policy, self._home, attached=False)
        info = self.detect()
        cmd = self._command()
        if not info.usable or cmd is None:
            raise BackendUnavailableError(info.reason or "Claude Code is not available")
        with_token = info.login_source == "oauth_token"
        env = {**self._env(info.billing, oauth_token=with_token), **policy.tool_env()}
        policy = with_config_dir(policy, env)
        check_worktree(policy, self._home)
        if len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES:
            raise ValueError("the prompt is larger than Claude Code's 10 MB stdin limit")
        model = model or self.model
        if model is None:  # never fall back to the CLI's default (T81)
            parser = ClaudeStreamParser(policy.worktree, billing=info.billing)
            return parser.finish(Outcome.ERROR, no_model(BACKEND_NAME))
        argv = build_argv(
            cmd, policy, budget, billing=info.billing, model=model, effort=self.effort
        )
        parser = ClaudeStreamParser(
            policy.worktree,
            billing=info.billing,
            requested_tools=requested_tools(policy),
            exact_tools=policy.read_only,
            backend_version=info.version or "",
            effort=self.effort,
        )
        stubs = existing_stubs(policy)
        session = Session(argv, policy.worktree, env, prompt)
        try:
            result = session.drive(parser, budget, on_event, on_raw, cancel)
        finally:
            session.close()
            remove_new_stubs(policy, stubs)
        token = env.get(OAUTH_TOKEN_VAR)
        if not token:
            return result
        # Claude Code's own errors could quote what it was given (as for Codex, T84).
        error = None if result.error is None else result.error.replace(token, REDACTED)
        summary = result.summary.replace(token, REDACTED)
        return dataclasses.replace(result, summary=summary, error=error)

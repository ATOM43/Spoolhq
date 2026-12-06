"""The token SpoolHQ gives an agent CLI for a custom endpoint (``base_url``).

With a custom endpoint the CLI must never fall back to the user's own subscription
login, which it would send to that address. So SpoolHQ supplies a credential itself: a
fixed dummy for an endpoint on this machine (local servers such as Ollama ignore it),
otherwise ``SPOOLHQ_ENDPOINT_TOKEN_<BACKEND>`` from the environment or the OS keychain
(``keyring``, service ``spoolhq``, key ``endpoint:<backend>``). See ``docs/agents.md``.

Also the parts of a named endpoint (T84) the adapters need: ``CustomEndpoint``, its
Codex provider id and key variable, and ``RefusedRunner`` for one that can't be used.
"""

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import keyring
from keyring.errors import KeyringError

from spoolhq.services.agents.model import BackendInfo, RunResult
from spoolhq.services.agents.runner import BackendUnavailableError

logger = logging.getLogger(__name__)

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
LOCAL_TOKEN = "spoolhq-local-endpoint"  # noqa: S105 - a public dummy
"""What a local endpoint gets: never a real credential."""
KEYRING_SERVICE = "spoolhq"


def token_var(backend: str) -> str:
    """``SPOOLHQ_ENDPOINT_TOKEN_CLAUDE_CODE_CLI`` for ``claude-code-cli``."""
    return "SPOOLHQ_ENDPOINT_TOKEN_" + re.sub(r"[^A-Z0-9]", "_", backend.upper())


def keyring_key(backend: str) -> str:
    return f"endpoint:{backend}"


def missing_token(backend: str, base_url: str) -> str:
    return (
        f"custom endpoint {base_url} needs its own token; "
        f"run spool secrets set {keyring_key(backend)}"
    )


def endpoint_token(backend: str, base_url: str) -> str | None:
    """The token for ``base_url``; None for a remote endpoint without one."""
    if urlsplit(base_url).hostname in LOCAL_HOSTS:
        return LOCAL_TOKEN
    token = os.environ.get(token_var(backend), "").strip()
    if token:
        return token
    try:
        stored = keyring.get_password(KEYRING_SERVICE, keyring_key(backend))
    except (KeyringError, RuntimeError) as exc:
        logger.warning("cannot read the OS keychain", extra={"error": type(exc).__name__})
        return None
    return (stored or "").strip() or None


def store_endpoint_token(backend: str, token: str) -> None:
    """Save ``token`` in the OS keychain; KeyringError if there is no usable keychain."""
    if not token.strip():
        raise ValueError("the token is empty")
    keyring.set_password(KEYRING_SERVICE, keyring_key(backend), token.strip())


# --- custom endpoints a project names (T84) ------------------------------------------

ENDPOINT_NAME = re.compile(r"[a-z0-9_-]{1,40}")
"""An endpoint's name: it becomes part of a Codex provider id and an environment variable."""
PROVIDER_PREFIX = "spoolhq_"
RESERVED_PROVIDER_IDS = frozenset({"openai", "ollama", "lmstudio"})
"""Codex 0.166.0 stops when ``model_providers`` overrides one of its built-ins."""
KEY_VAR_PREFIX = "SPOOLHQ_ENDPOINT_KEY_"


def provider_id(name: str) -> str:
    """The Codex model provider an endpoint becomes: ``spoolhq_<name>``."""
    return PROVIDER_PREFIX + name


def key_var(name: str) -> str:
    """``SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM`` for ``local-llm``: where a headless machine puts
    the key, and the variable the child gets it in. Codex drops variables named like
    ``KEY`` from the agent's own commands, so the agent never sees it."""
    return KEY_VAR_PREFIX + name.upper().replace("-", "_")


@dataclass(frozen=True)
class CustomEndpoint:
    """An endpoint resolved for one run: everything the Codex adapter needs, read from
    this machine's ``endpoints.yaml`` and key sources, never from ``project.yaml``."""

    name: str
    label: str | None
    base_url: str
    key: str = field(repr=False)
    context_window: int | None = None

    @property
    def provider(self) -> str:
        return provider_id(self.name)

    @property
    def key_var(self) -> str:
        return key_var(self.name)

    def redact(self, text: str) -> str:
        return text.replace(self.key, REDACTED) if self.key else text


REDACTED = "[redacted]"


class RefusedRunner:
    """Stands in for a role whose endpoint can't be used here: it reports why and never
    starts an agent, so a refusal can't turn into a run on another backend or endpoint."""

    def __init__(self, name: str, reason: str) -> None:
        self.name = name
        self.reason = reason

    def detect(self) -> BackendInfo:
        return BackendInfo(
            name=self.name,
            installed=True,
            version=None,
            logged_in=False,
            auth_method=None,
            billing="unknown",
            policy_enforceable=False,
            reason=self.reason,
        )

    def run(self, *_args: Any, **_kwargs: Any) -> RunResult:
        raise BackendUnavailableError(self.reason)

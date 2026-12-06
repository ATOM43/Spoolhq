"""Secrets: whether each of SpoolHQ's secrets is set and where, and storing or removing
one in the OS keychain (``keyring``, service ``spoolhq``). The environment variable wins
over the keychain, as in the code that uses each secret. Values are never returned,
logged or written to a file."""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from spoolhq.services.agents import agent_sdk, claude_config
from spoolhq.services.agents.endpoint import key_var
from spoolhq.services.github import token as github

logger = logging.getLogger(__name__)

SecretName = Literal["anthropic", "github", "clickup"]
SecretSource = Literal["keychain", "env"]
KEYRING_SERVICE = "spoolhq"
# name -> (environment variable, keychain key)
SECRETS: dict[SecretName, tuple[str, str]] = {
    "anthropic": (claude_config.API_KEY_VAR, agent_sdk.KEYRING_KEY),
    "github": (github.ENV_VAR, github.KEYRING_KEY),
    "clickup": ("SPOOLHQ_CLICKUP_TOKEN", "clickup"),
}


@dataclass(frozen=True)
class SecretStatus:
    set: bool
    source: SecretSource | None


def _lookup(name: SecretName) -> tuple[str, SecretSource] | None:
    env_var, key = SECRETS[name]
    from_env = os.environ.get(env_var, "").strip()
    if from_env:
        return from_env, "env"
    try:
        stored = (keyring.get_password(KEYRING_SERVICE, key) or "").strip()
    except (KeyringError, RuntimeError) as exc:
        logger.warning("cannot read the OS keychain", extra={"error": type(exc).__name__})
        return None
    return (stored, "keychain") if stored else None


def secret_status(name: SecretName) -> SecretStatus:
    found = _lookup(name)
    return SecretStatus(True, found[1]) if found else SecretStatus(False, None)


def read_secret(name: SecretName) -> str | None:
    """The value the daemon would use (env first), for the daemon's own calls only."""
    found = _lookup(name)
    return found[0] if found else None


def store_secret(name: SecretName, value: str) -> None:
    """Save ``value`` in the keychain; ValueError if empty, KeyringError without a keychain."""
    if not value.strip():
        raise ValueError(f"the {name} secret is empty")
    keyring.set_password(KEYRING_SERVICE, SECRETS[name][1], value.strip())


def delete_secret(name: SecretName) -> None:
    """Remove it from the keychain; nothing happens if it isn't there."""
    try:
        keyring.delete_password(KEYRING_SERVICE, SECRETS[name][1])
    except PasswordDeleteError:
        return


def endpoint_account(name: str) -> str:
    """The keychain key for a custom endpoint's API key (T78), apart from the fixed ones."""
    return f"endpoint-key:{name}"


def read_endpoint_key(name: str) -> str | None:
    """The endpoint's key, for the daemon's own requests only; None if none is stored."""
    try:
        stored = keyring.get_password(KEYRING_SERVICE, endpoint_account(name))
    except (KeyringError, RuntimeError) as exc:
        logger.warning("cannot read the OS keychain", extra={"error": type(exc).__name__})
        return None
    return (stored or "").strip() or None


def store_endpoint_key(name: str, value: str) -> None:
    """Save it; ValueError if empty, KeyringError without a keychain."""
    if not value.strip():
        raise ValueError("the key is empty; a local server that needs none takes any placeholder")
    keyring.set_password(KEYRING_SERVICE, endpoint_account(name), value.strip())


def delete_endpoint_key(name: str) -> None:
    """Remove it; nothing happens if it isn't there."""
    try:
        keyring.delete_password(KEYRING_SERVICE, endpoint_account(name))
    except PasswordDeleteError:
        return


class KeychainUnavailableError(Exception):
    """The OS keychain raised, as on a headless Linux box with no secret service."""


def endpoint_key(name: str, environ: Mapping[str, str] = os.environ) -> str | None:
    """A run's key for endpoint ``name``: ``SPOOLHQ_ENDPOINT_KEY_<NAME>`` first, then the
    keychain; None when neither has one. KeychainUnavailableError when the keychain
    raises rather than holding nothing, so the caller can name the variable instead."""
    from_env = environ.get(key_var(name), "").strip()
    if from_env:
        return from_env
    try:
        stored = keyring.get_password(KEYRING_SERVICE, endpoint_account(name))
    except (KeyringError, RuntimeError) as exc:
        raise KeychainUnavailableError(type(exc).__name__) from None
    return (stored or "").strip() or None

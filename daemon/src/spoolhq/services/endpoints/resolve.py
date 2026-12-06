"""Resolving the endpoint a project's role names (T84) against this machine.

``project.yaml`` holds only the endpoint's name and a model; the URL, wire API, label and
context window come from ``endpoints.yaml`` here, and the key from
``SPOOLHQ_ENDPOINT_KEY_<NAME>`` or the keychain. Anything missing refuses the run with a
reason. Nothing falls back to a built-in backend, another endpoint or a default model.
"""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from spoolhq.services.agents import AgentRunner, make_runner
from spoolhq.services.agents.codex_config import BACKEND_NAME as CODEX
from spoolhq.services.agents.endpoint import CustomEndpoint, RefusedRunner, key_var
from spoolhq.services.endpoints import EndpointError, EndpointNotFoundError, get_endpoint
from spoolhq.services.secrets import KeychainUnavailableError, endpoint_key

if TYPE_CHECKING:  # projects imports this module from runner_for
    from spoolhq.services.projects import Agents, Role

ROLES: tuple["Role", ...] = ("planner", "implementer", "reviewer")


class EndpointRefusal(Exception):
    """Why a role's endpoint can't be used for a run on this machine."""


def missing(name: str) -> str:
    return (
        f"endpoint {name!r} is not defined on this machine; "
        "define it in Settings → Agents on this machine"
    )


def chat_refusal(name: str) -> str:
    return (
        f"endpoint {name!r} uses wire API chat, but Codex accepts responses only; "
        "change the endpoint to responses or pick another backend"
    )


def resolve(
    home: Path,
    name: str,
    backend: str,
    model: str | None,
    environ: Mapping[str, str] = os.environ,
) -> CustomEndpoint:
    """Endpoint ``name`` ready for a run of ``backend`` with ``model``; EndpointRefusal
    with the reason when it can't be. No message ever holds the key."""
    if backend != CODEX:
        raise EndpointRefusal(
            f"backend {backend!r} can't use custom endpoint {name!r}; only {CODEX} can"
        )
    try:
        endpoint = get_endpoint(home, name)
    except EndpointNotFoundError:
        raise EndpointRefusal(missing(name)) from None
    except EndpointError as exc:
        raise EndpointRefusal(f"cannot read endpoint {name!r}: {exc}") from None
    if endpoint.wire_api != "responses":
        raise EndpointRefusal(chat_refusal(name))
    if model is None:
        raise EndpointRefusal(f"no model is set for endpoint {name!r}; pick one in Settings")
    try:
        key = endpoint_key(name, environ)
    except KeychainUnavailableError as exc:
        raise EndpointRefusal(
            f"the OS keychain is unavailable ({exc}) so endpoint {name!r} has no key; "
            f"set {key_var(name)} instead"
        ) from None
    if key is None:
        raise EndpointRefusal(
            f"endpoint {name!r} has no key: store one in Settings → Agents or set "
            f"{key_var(name)}; a local server that needs none takes any placeholder"
        )
    return CustomEndpoint(
        name=name,
        label=endpoint.label,
        base_url=endpoint.base_url,
        key=key,
        context_window=endpoint.context_windows.get(model),
    )


def endpoint_runner(home: Path, backend: str, name: str, model: str | None) -> AgentRunner:
    """The role's runner through endpoint ``name``, or one that only refuses."""
    try:
        endpoint = resolve(home, name, backend, model)
    except EndpointRefusal as exc:
        return RefusedRunner(backend, str(exc))
    return make_runner(backend, model=model, endpoint=endpoint)


def role_endpoint(agents: "Agents", role: "Role") -> str | None:
    """The endpoint name ``role`` sets in ``project.yaml``, or None."""
    settings = getattr(agents, role)
    return None if settings is None else settings.endpoint


def role_refusal(agents: "Agents", role: "Role", home: Path) -> str | None:
    """Why ``role``'s endpoint refuses a run here, or None (also when it names none)."""
    name = role_endpoint(agents, role)
    if name is None:
        return None
    try:
        resolve(home, name, agents.backend_for(role), agents.model_for(role)[0])
    except EndpointRefusal as exc:
        return f"the {role}'s {exc}"
    return None


def first_refusal(agents: "Agents", home: Path) -> str | None:
    """The first role's refusal, checked before a run creates anything."""
    return next(filter(None, (role_refusal(agents, role, home) for role in ROLES)), None)

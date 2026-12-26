"""Resolving the endpoint a project's role names (T84) against this machine.

``project.yaml`` holds only the endpoint's name and a model; the URL, wire API, label and
context window come from ``endpoints.yaml`` here, and the key from
``SPOOLHQ_ENDPOINT_KEY_<NAME>`` or the keychain. Anything missing refuses the run with a
reason. Nothing falls back to a built-in backend, another endpoint or a default model.
``role_problem`` adds the rest of what a role needs before a run starts (T79).
"""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from spoolhq.services.agents import (
    AgentPolicy,
    AgentRunner,
    BackendInfo,
    CodexCliRunner,
    make_runner,
)
from spoolhq.services.agents.codex_config import BACKEND_NAME as CODEX
from spoolhq.services.agents.codex_config import refusal as policy_refusal
from spoolhq.services.agents.endpoint import CustomEndpoint, RefusedRunner, key_var
from spoolhq.services.agents.model import no_model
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


def role_problem(
    agents: "Agents",
    role: "Role",
    home: Path,
    worktrees_dir: Path | None = None,
    *,
    detected: dict[tuple[str, str | None], BackendInfo] | None = None,
) -> str | None:
    """Why ``role`` can't run here, naming it, or None (T79): its endpoint refuses, it has
    no model, or its backend isn't installed, isn't logged in or can't enforce the role's
    policy. What the adapter's ``run`` would refuse, without starting an agent; whether the
    account may use the model or has quota left, only a real request shows. ``detected``
    keeps each backend's answer between roles; ``worktrees_dir`` is where the role would
    work, when that is a ticket's worktree."""
    name, backend = role_endpoint(agents, role), agents.backend_for(role)
    if name is not None:
        try:
            resolve(home, name, backend, agents.model_for(role)[0])
        except EndpointRefusal as exc:
            return f"the {role}'s {exc}"
    runner = agents.runner_for(role)
    if getattr(runner, "model", "") is None:  # each adapter that takes one refuses without it
        return f"the {role} can't run: {no_model(backend)}"
    detected = {} if detected is None else detected
    # A backend has one base_url, so its name and the endpoint say what is asked.
    info = detected.get((backend, name)) or runner.detect()
    detected[backend, name] = info
    reason = _unavailable(info, role)
    if reason is None and worktrees_dir is not None and isinstance(runner, CodexCliRunner):
        reason = runner.worktree_refusal(worktrees_dir)
    return None if reason is None else f"the {role} can't run: {reason}"


def needs_model(agents: "Agents") -> bool:
    """Whether a role on the project's default backend has no model, which the user's own
    default can set."""
    return any(
        agents.backend_for(role) == agents.default
        and role_endpoint(agents, role) is None
        and agents.model_for(role)[0] is None
        for role in ROLES
    )


def _unavailable(info: BackendInfo, role: "Role") -> str | None:
    """Why the detected backend can't run ``role``. One that reports policy parts is judged
    on the role's own, so another role's missing part doesn't count."""
    policy = AgentPolicy(Path(), (), (), (), read_only=role != "implementer", role=role)
    refused = policy_refusal(policy, info.policy_parts, info.name) if info.policy_parts else None
    enforced = refused is None if info.policy_parts else info.policy_enforceable
    if info.installed and info.logged_in and enforced:
        return None
    return info.reason or refused or f"{info.name} is not available"


def first_problem(agents: "Agents", home: Path, worktrees_dir: Path | None = None) -> str | None:
    """The first role's problem, checked before a run changes anything. Roles that share a
    backend and endpoint ask it once."""
    detected: dict[tuple[str, str | None], BackendInfo] = {}
    for role in ROLES:
        # The planner reads the repository or an empty folder, never a ticket's worktree.
        where = None if role == "planner" else worktrees_dir
        if problem := role_problem(agents, role, home, where, detected=detected):
            return problem
    return None

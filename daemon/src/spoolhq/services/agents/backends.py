"""The agent backends SpoolHQ knows about: a registry from name to adapter factory.

``project.yaml``'s ``agents.*`` names a backend; ``make_runner`` builds its runner with
the optional custom endpoint (``base_url``) and ``model`` from ``agents.backends``, and the
role's ``effort``.
"""

from collections.abc import Callable

from spoolhq.services.agents.agent_sdk import BACKEND_NAME as SDK_NAME
from spoolhq.services.agents.agent_sdk import AgentSdkRunner
from spoolhq.services.agents.claude_cli import ClaudeCliRunner
from spoolhq.services.agents.claude_stream import BACKEND_NAME
from spoolhq.services.agents.codex_cli import CodexCliRunner
from spoolhq.services.agents.codex_config import BACKEND_NAME as CODEX_NAME
from spoolhq.services.agents.endpoint import CustomEndpoint
from spoolhq.services.agents.runner import AgentRunner

BackendFactory = Callable[[str | None, str | None, str | None], AgentRunner]
"""``factory(base_url, model, effort)`` builds a runner for that endpoint, model and effort."""

BACKENDS: dict[str, BackendFactory] = {
    # Tests add fakes here (the ``fake_backend`` fixture).
    BACKEND_NAME: lambda base_url, model, effort: ClaudeCliRunner(
        base_url=base_url, model=model, effort=effort
    ),
    CODEX_NAME: lambda base_url, model, effort: CodexCliRunner(
        base_url=base_url, model=model, effort=effort
    ),
    SDK_NAME: lambda base_url, model, effort: AgentSdkRunner(
        base_url=base_url, model=model, effort=effort
    ),
}

CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
EFFORT_LEVELS: dict[str, tuple[str, ...]] = {
    BACKEND_NAME: CLAUDE_EFFORTS,
    CODEX_NAME: ("low", "medium", "high", "xhigh"),
    SDK_NAME: CLAUDE_EFFORTS,
}
"""The effort levels a role on each backend may ask for (T176). Claude Code takes
the next lower one when the model lacks a level; Codex sends what it is given."""


def effort_problem(backend: str, effort: str, *, custom_endpoint: bool) -> str | None:
    """Why ``backend`` can't be asked for ``effort``, or None."""
    if custom_endpoint:
        return "a custom endpoint takes no effort level; remove it"
    levels = EFFORT_LEVELS.get(backend, ())
    if effort in levels:
        return None
    if not levels:
        return f"{backend} takes no effort level; remove it"
    return f"{backend} has no level {effort!r}; use {', '.join(levels[:-1])} or {levels[-1]}"


READ_ONLY_SHELL = frozenset({CODEX_NAME})
"""Backends whose read-only agent (reviewer, planner) can still run read-only shell
commands; Claude Code's has no shell at all (DECISIONS 265)."""


def backend_names() -> tuple[str, ...]:
    """The registered backend names, in registration order."""
    return tuple(BACKENDS)


def make_runner(
    name: str,
    *,
    base_url: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    endpoint: CustomEndpoint | None = None,
) -> AgentRunner:
    """The runner for backend ``name``; ValueError for an unknown name. Only Codex takes a
    named ``endpoint`` (T84); resolution refuses one on any other backend."""
    if endpoint is not None:
        if name != CODEX_NAME:
            raise ValueError(f"backend {name!r} can't use a custom endpoint")
        return CodexCliRunner(model=model, endpoint=endpoint)
    factory = BACKENDS.get(name)
    if factory is None:
        raise ValueError(f"unknown backend {name!r}; expected one of: {', '.join(BACKENDS)}")
    return factory(base_url, model, effort)


def available_runners() -> list[AgentRunner]:
    """One runner per supported backend, for detection."""
    return [ClaudeCliRunner(), CodexCliRunner(), AgentSdkRunner()]

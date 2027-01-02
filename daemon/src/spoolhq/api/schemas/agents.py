"""Response models of ``GET /api/agents``: what ``spool agents`` shows."""

from typing import Literal

from pydantic import BaseModel

from spoolhq.services.agents import BackendInfo
from spoolhq.services.agents.backends import EFFORT_LEVELS
from spoolhq.services.agents.model import LoginSource
from spoolhq.services.agents.suggestions import Source
from spoolhq.services.codegraph import Status
from spoolhq.services.modelcheck import CheckOutcome
from spoolhq.services.projects import BackendSettings
from spoolhq.services.projects.agent_settings import BackendName


class BackendView(BaseModel):
    name: str
    installed: bool
    version: str | None
    logged_in: bool
    auth_method: str | None
    billing: str
    policy_enforceable: bool
    reason: str | None
    policy_parts: dict[str, dict[str, bool]]
    usable: bool
    login_source: LoginSource | None = None
    """Where Claude Code's login comes from; None for the other backends."""
    effort_levels: list[str]
    """The levels a role on it may ask for (``agents.<role>.effort``)."""
    login_problem: str | None = None
    """The login expired or couldn't be checked; None for a plain "not logged in"."""

    @classmethod
    def of(cls, info: BackendInfo) -> "BackendView":
        return cls(
            name=info.name,
            installed=info.installed,
            version=info.version,
            logged_in=info.logged_in,
            auth_method=info.auth_method,
            billing=str(info.billing),
            policy_enforceable=info.policy_enforceable,
            reason=info.reason,
            policy_parts={role: dict(parts) for role, parts in info.policy_parts.items()},
            usable=info.usable,
            effort_levels=list(EFFORT_LEVELS.get(info.name, ())),
            login_source=info.login_source,
            login_problem=info.login_problem,
        )


class GraphifyView(BaseModel):
    """SpoolHQ's own Graphify, which makes the code map; never one that the user installed."""

    state: Literal["ready", "not_downloaded", "unavailable"]
    """``not_downloaded``: it is fetched when it is first needed. ``unavailable``: there is
    none for this system."""
    version: str | None
    size: int | None
    """The download's bytes."""

    @classmethod
    def of(cls, found: Status) -> "GraphifyView":
        return cls(state=found.state, version=found.version, size=found.size)


class AgentsView(BaseModel):
    backends: list[BackendView]
    graphify: GraphifyView
    fake_runner: str | None = None
    """The ``SPOOLHQ_DEV_FAKE_RUNNER`` scenario every role replays, or None (development)."""


class ModelSuggestions(BaseModel):
    """``GET /api/projects/{name}/agents/models``: suggestions, never a whitelist."""

    models: list[str]
    source: Source
    version: str | None
    """The shipped list's version."""
    reason: str | None
    """Why the list is empty."""


class AgentTest(BackendSettings):
    """``POST /api/projects/{name}/agents/test``: the backend, model and endpoint to try,
    as the form holds them (saved or not), checked like ``project.yaml``'s."""

    backend: BackendName
    effort: str | None = None
    """One of the backend's ``effort_levels``; null for the model's default."""


class AgentTestResult(BaseModel):
    """A fixed message and the model the backend reported using; never CLI output."""

    outcome: CheckOutcome
    message: str
    model_requested: str | None
    model_used: str | None

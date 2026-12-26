"""Response models of the daemon settings and secrets endpoints."""

from pydantic import BaseModel, ConfigDict, Field

from spoolhq.core.config import DesktopSettings
from spoolhq.services.projects.agent_settings import BackendName, ModelName
from spoolhq.services.secrets import SecretSource


class SecretView(BaseModel):
    """Whether a secret is set and where; never its value."""

    set: bool
    source: SecretSource | None


class DaemonSettings(BaseModel):
    host: str
    port: int
    log_level: str
    projects_dir: str
    worktrees_dir: str
    allowed_origins: list[str]
    secrets: dict[str, SecretView]
    """``anthropic``, ``github`` and ``clickup``."""
    desktop: DesktopSettings
    """``[desktop]`` in ``config.toml``, read by the desktop app."""


class AgentDefaultsUpdate(BaseModel):
    """``PUT /api/settings/agents``, checked like ``project.yaml``'s; null means none."""

    model_config = ConfigDict(extra="forbid")

    default_backend: BackendName | None = None
    default_model: ModelName | None = None


class SecretValue(BaseModel):
    value: str = Field(min_length=1, max_length=10_000)


class SecretTest(BaseModel):
    """The outcome of testing a secret against its provider, in fixed words only."""

    ok: bool
    message: str

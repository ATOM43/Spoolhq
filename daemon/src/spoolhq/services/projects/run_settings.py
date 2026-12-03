"""``project.yaml``'s ``run`` section: how approved work lands and unattended mode."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

UnattendedRule = Literal[
    "protected_paths",
    "new_dependencies",
    "secret_scan",
    "test_guard",
    "repo_safety",
    "needs_human",
    "unanchored_criteria",
]
"""The checks unattended mode never grants unless ``run.unattended_allow`` names them."""


class RunSettings(BaseModel):
    """``integration``: ``local`` merges approved tickets into the default branch;
    ``hold`` waits for ``spool run integrate`` (docs/integration.md). ``unattended``
    grants the pauses that only ask a person and lets ``run all`` carry on past a
    blocked ticket; ``budget_*`` cap one such run (docs/run-loop.md#unattended-mode)."""

    model_config = ConfigDict(extra="forbid")

    integration: Literal["local", "hold"] = "local"
    unattended: bool = False
    unattended_allow: list[UnattendedRule] = Field(default_factory=list)
    """Rules unattended mode may grant anyway, one by one. ``secret_scan``,
    ``test_guard`` and ``repo_safety`` are gates or guards that send work back or block
    in every mode, so naming them grants nothing."""
    budget_tokens: int | None = Field(default=None, ge=1)
    """Weighted tokens one unattended ``run all`` may spend before it pauses."""
    budget_minutes: int | None = Field(default=None, ge=1)
    """Minutes one unattended ``run all`` may work before it pauses."""

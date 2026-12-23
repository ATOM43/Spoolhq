"""``project.yaml``'s ``run`` section: how approved work lands and unattended mode."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

UnattendedRule = Literal[
    "protected_paths",
    "new_dependencies",
    "needs_human",
    "unanchored_criteria",
    "resolver_touched",
    "unverified_items",
]
"""The checks unattended mode never grants unless ``run.unattended_allow`` names them."""

ALWAYS_BLOCK = ("secret_scan", "test_guard", "repo_safety")
"""Gates and guards that block in every mode, so no run setting can waive them."""


class RunSettings(BaseModel):
    """``integration``: ``local`` merges approved tickets into the default branch;
    ``hold`` waits for ``spool run integrate`` (docs/integration.md). ``unattended``
    grants the pauses that only ask a person and lets ``run all`` carry on past a
    blocked ticket; ``budget_*`` cap one such run (docs/run-loop.md#unattended-mode)."""

    model_config = ConfigDict(extra="forbid")

    integration: Literal["local", "hold"] = "local"
    unattended: bool = False
    resolve_blocks: bool = False
    """Unattended only: an agent may edit a blocked ticket's acceptance criteria (T95,
    docs/run-loop.md#the-block-resolver)."""
    unattended_allow: list[UnattendedRule] = Field(default_factory=list)
    """Rules unattended mode may grant anyway, one by one. ``ALWAYS_BLOCK`` is refused."""
    budget_tokens: int | None = Field(default=None, ge=1)
    """Weighted tokens one unattended ``run all`` may spend before it pauses."""
    budget_minutes: int | None = Field(default=None, ge=1)
    """Minutes one unattended ``run all`` may work before it pauses."""

    @field_validator("unattended_allow", mode="before")
    @classmethod
    def _no_gates(cls, value: Any) -> Any:
        named = [rule for rule in ALWAYS_BLOCK if isinstance(value, list) and rule in value]
        if named:
            raise ValueError(
                f"{', '.join(named)} block in every mode and cannot be listed here; "
                "waiving a gate is a change to the gate, not a run setting"
            )
        return value

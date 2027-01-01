"""Request and response models of checking the stack commands."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from spoolhq.services.creation import Check, StackCommands

Gate = Literal["install", "lint", "test"]


class CheckCommands(BaseModel):
    model_config = ConfigDict(extra="forbid")

    commands: StackCommands | None = None
    """What to check, in the order install, lint, test, such as a text that isn't saved yet.
    Lint and test usually need the install command in the same copy. Null: the project's own."""


class CheckedCommand(BaseModel):
    gate: Gate
    command: str
    status: Literal["passed", "failed", "timed_out", "error"]
    """``error``: the program wasn't found or couldn't start."""
    output: str
    """The trimmed output (the error message for ``error``), without control characters."""


class CommandsCheckView(BaseModel):
    state: Literal["running", "done", "stopped", "failed"]
    """``failed``: nothing could be checked, for ``message``."""
    commands: dict[Gate, str]
    """What is checked. One without a result is next, or wasn't run because install failed."""
    results: list[CheckedCommand] = Field(default_factory=list)
    message: str | None

    @classmethod
    def of(cls, check: Check) -> "CommandsCheckView":
        return cls.model_validate({**vars(check), "results": [vars(r) for r in check.results]})

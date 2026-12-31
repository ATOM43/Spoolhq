"""Request and response models of the endpoints that move a project's plan."""

from pydantic import BaseModel, ConfigDict

from spoolhq.services.moving import Preview
from spoolhq.services.projects.open_move import Place


class MovePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to: Place


class MoveView(BaseModel):
    """What moving the plan would do."""

    to: Place
    now: Place
    """Where the plan is."""
    opened: bool
    """A move was cut short: nothing of the project runs until moving again finished it."""
    files: list[str]
    """What the commit adds or removes, as paths in the repository."""
    tickets: int
    question: str
    """What to ask before it: what the commit does, and who can read the plan afterwards."""
    problem: str | None
    """Why the plan can't be moved now, and what to do; null when it can."""

    @classmethod
    def of(cls, preview: Preview) -> "MoveView":
        return cls.model_validate(vars(preview))

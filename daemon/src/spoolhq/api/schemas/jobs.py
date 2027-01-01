"""Response models of the job endpoints."""

from typing import Literal

from pydantic import BaseModel

from spoolhq.services.creation import Job


class StepView(BaseModel):
    name: Literal["workspace", "repo", "commands", "commit", "plan", "open"]
    title: str
    state: Literal["pending", "running", "passed", "failed", "skipped"]
    duration_s: float | None
    passed: list[Literal["install", "lint", "test"]]
    """For ``commands``: the commands that passed so far, in order (empty for the rest)."""
    failed: list[Literal["install", "lint", "test"]]
    """For ``commands`` of existing code: the commands that didn't pass. The project stays."""
    message: str | None
    """For a failure: a fixed message. For a skipped ``plan``: why the plan stays on this
    machine. For skipped ``commands``: what didn't pass, a line each."""
    output: str | None
    """For a failure, also of skipped ``commands``: the trimmed output or error."""
    field: str | None
    """For a failure: the request field that caused it, like ``commands.test``."""


class RollbackView(BaseModel):
    removed: list[str]
    """What the job had created and deleted again, newest first."""
    left: list[str]
    """What it couldn't delete; empty when the rollback is complete."""


class JobView(BaseModel):
    id: str
    project: str
    source: Literal["template", "existing", "empty", "plan"]
    state: Literal["running", "succeeded", "failed", "cancelled"]
    can_cancel: bool
    """False while a cancel changes nothing: something is on GitHub or in the user's
    repository."""
    complete: bool
    """The project is there and stays: a cancel only skips the check of its commands."""
    steps: list[StepView]
    rollback: RollbackView | None
    """Set after a failure or cancel."""

    @classmethod
    def of(cls, job: Job) -> "JobView":
        return cls.model_validate(
            {
                "id": job.id,
                "project": job.project,
                "source": job.source,
                "state": job.state,
                "can_cancel": job.can_cancel,
                "complete": job.complete,
                "steps": [vars(step) for step in job.steps],
                "rollback": vars(job.rollback) if job.rollback else None,
            }
        )

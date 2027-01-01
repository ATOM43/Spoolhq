"""Models of an audit: its start, the job, the last report, what changed since the one before
and what the user decided."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from spoolhq.services.audit import (
    Choice,
    ChoiceError,
    Comparison,
    PartName,
    Report,
    compare,
    last_reports,
    read_choice,
)
from spoolhq.services.runloop import AuditJob


class StartAudit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wish: str | None = Field(default=None, max_length=2_000)
    """What bothers the user; the agent looks at it first."""
    measure_only: bool = False
    """No agent reads the code."""


class AuditJobView(BaseModel):
    run_id: int
    """The ``audit`` run that records the job's steps."""
    state: Literal["running", "succeeded", "failed", "cancelled"]
    step: PartName
    """The part that is measured now; the last one once the job ended."""
    started_at: str
    error: str | None

    @classmethod
    def of(cls, job: AuditJob) -> "AuditJobView":
        return cls.model_validate({key: getattr(job, key) for key in cls.model_fields})


class AuditView(BaseModel):
    job: AuditJobView | None
    """The last audit since the daemon started."""
    report: Report | None
    """The last report. Its texts are from the repository (untrusted)."""
    comparison: Comparison | None
    """With the report before it; null for the first one."""
    choice: Choice | None
    """What the user decided; null when its file can't be read. The answer's ETag is its own."""
    choice_error: str | None

    @classmethod
    def of(cls, run_data: Path, job: AuditJob | None) -> "AuditView":
        now, before = (*last_reports(run_data), None, None)[:2]
        choice, error = None, None
        try:
            choice = read_choice(run_data)
        except ChoiceError as exc:
            error = str(exc)
        return cls(
            job=None if job is None else AuditJobView.of(job),
            report=now,
            comparison=compare(before, now) if now and before else None,
            choice=choice,
            choice_error=error,
        )

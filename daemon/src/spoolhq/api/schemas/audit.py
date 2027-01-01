"""Response models of an audit: the job, the last report and what changed since the one before."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from spoolhq.services.audit import Comparison, PartName, Report, compare, last_reports
from spoolhq.services.runloop import AuditJob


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

    @classmethod
    def of(cls, run_data: Path, job: AuditJob | None) -> "AuditView":
        now, before = (*last_reports(run_data), None, None)[:2]
        return cls(
            job=None if job is None else AuditJobView.of(job),
            report=now,
            comparison=compare(before, now) if now and before else None,
        )

"""Request and response models of ``CONTEXT.md``'s state and its draft from the code."""

from typing import Literal

from pydantic import BaseModel, Field

from spoolhq.services.projects import ContextState, ContextStatus
from spoolhq.services.runloop import DescribeJob


class StartDescription(BaseModel):
    replace: bool = False
    """A text that the user wrote or changed may be replaced; 409 without it."""


class DescribeJobView(BaseModel):
    run_id: int
    """The ``describe`` run that records the job's usage and transcript."""
    state: Literal["running", "succeeded", "failed", "cancelled"]
    step: Literal["graphify", "code_map", "read"]
    """Getting Graphify, mapping the code, reading the project; the last one once it ended."""
    started_at: str
    error: str | None
    """After a failure: why. The text is as it was."""
    kept: bool
    """The user changed ``CONTEXT.md`` meanwhile: their text stayed, the draft is gone."""
    skipped: list[Literal["graphify", "code_map", "read"]]
    """The steps without a result, since there is no code map; ``notes`` says why."""
    notes: list[str]
    """What to know about the draft, such as why there was no code map (untrusted)."""

    @classmethod
    def of(cls, job: DescribeJob) -> "DescribeJobView":
        return cls.model_validate({key: getattr(job, key) for key in cls.model_fields})


class ClaimView(BaseModel):
    """What the documentation says and the code doesn't show (untrusted)."""

    claim: str
    source: str | None
    """A file or folder in the repository; null when the one it named isn't there."""
    why: str


class FeatureTextView(BaseModel):
    """A feature that ``CONTEXT.md`` has only in part, or not at all (untrusted)."""

    name: str
    what: str
    """In full."""


class ContextView(BaseModel):
    state: ContextState
    """``missing``: blank or the starter text. ``unconfirmed``: it waits for the user."""
    offered: bool
    """SpoolHQ can draft it from the code."""
    described: bool
    """It was drafted from the code, so no plan can be generated from it."""
    edited: bool
    """A new draft would replace what the user wrote; ask first, then send ``replace``."""
    commit: str | None
    """The commit that was described."""
    unconfirmed: list[ClaimView]
    """What couldn't be confirmed in the code; empty once the text is confirmed."""
    shortened: list[FeatureTextView]
    """The features whose text was shortened to fit; empty once the text is confirmed."""
    left_out: list[FeatureTextView]
    """The features that didn't fit at all; empty once the text is confirmed."""
    commits_to: str | None
    """The branch that confirming commits ``CONTEXT.md`` to; null when it commits nothing."""
    pushes: bool
    """That commit is pushed too."""
    planner_backend: str
    planner_model: str | None
    """What a draft uses; null is the backend's own default model."""
    planner_effort: str | None
    """Likewise; null is the model's default."""
    etag: str
    """Of the text, as ``GET …/spec`` gives it; send it back to confirm."""
    job: DescribeJobView | None
    """The last draft since the daemon started."""

    @classmethod
    def of(cls, status: ContextStatus, etag: str, job: DescribeJob | None) -> "ContextView":
        lists = {
            key: [entry.model_dump() for entry in getattr(status, key)]
            for key in ("unconfirmed", "shortened", "left_out")
        }
        view = DescribeJobView.of(job) if job is not None else None
        return cls.model_validate({**vars(status), **lists, "etag": etag, "job": view})


class ConfirmContext(BaseModel):
    etag: str = Field(max_length=80)
    """Of the text that the user read."""

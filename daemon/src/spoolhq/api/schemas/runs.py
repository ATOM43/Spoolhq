"""Request and response models of the run endpoints."""

from dataclasses import asdict
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from spoolhq.services.runloop import (
    Current,
    FollowUp,
    Merged,
    Mode,
    Resolution,
    Then,
    describe,
    describe_lock,
)
from spoolhq.services.runs import Attempt, How, Run, RunPage, RunStats

NOTE_MAX = 100_000


class Reject(BaseModel):
    note: str = Field(min_length=1, max_length=NOTE_MAX)
    """What should change: the new attempt's prompt has it (blank is refused with 409)."""


class UnblockSeveral(Reject):
    """The blocked tickets to go on with, all with the same note."""

    tickets: list[Annotated[str, Field(pattern=r"^T\d{2,3}$")]] = Field(min_length=1, max_length=50)
    reset_retries: bool = True
    """Give each run its full gate and review retries again."""
    then: Then = "run_all"
    """What follows them: every ready ticket, as in ``run/all``, or nothing (``stop``)."""


class RuleHitView(BaseModel):
    rule: str
    detail: str


class PolicyView(BaseModel):
    """The run's latest merge-policy decision."""

    mode: str
    """``direct``, ``pr`` or ``approval``."""
    rules: list[RuleHitView]
    summary: str
    """``needs you: diff_size (812 lines > 400), …``; empty when no rule holds."""

    @classmethod
    def of(cls, policy: dict[str, Any]) -> "PolicyView":
        rules = policy.get("rules", [])
        return cls(
            mode=str(policy.get("mode", "")),
            rules=[RuleHitView(rule=r["rule"], detail=r["detail"]) for r in rules],
            summary=describe(rules),
        )


class RunView(BaseModel):
    id: int
    kind: str
    ticket_id: str
    status: str
    reason: str | None
    started_at: str
    ended_at: str | None
    reset_at: str | None
    progress_note: str | None
    pr_number: int | None = None
    """The pull request the run was delivered as (GitHub delivery)."""
    pr_url: str | None = None
    policy: PolicyView | None = None
    """The merge policy's latest decision for the run (T18)."""

    @classmethod
    def of(cls, run: Run) -> "RunView":
        return cls(
            id=run.id,
            kind=run.kind.value,
            ticket_id=run.ticket_id,
            status=run.status.value,
            reason=run.reason,
            started_at=run.started_at,
            ended_at=run.ended_at,
            reset_at=run.reset_at,
            progress_note=run.progress_note,
            pr_number=run.pr_number,
            pr_url=run.pr_url,
            policy=PolicyView.of(run.policy) if run.policy is not None else None,
        )


class PhaseLine(BaseModel):
    id: int
    """The event id; ids only grow, so a client prints the lines above the last it saw."""
    text: str


class MergedView(BaseModel):
    ticket_id: str
    commit: str
    """The squash commit's full sha on the default branch."""
    tag: str

    @classmethod
    def of(cls, merged: Merged) -> "MergedView":
        return cls(ticket_id=merged.ticket_id, commit=merged.commit, tag=merged.tag)


class CurrentRun(BaseModel):
    project: str
    active: bool
    """A run is running or paused."""
    working: bool
    """A worker thread is on it (false once it ends or pauses)."""
    run: RunView | None
    """The active run, else the project's latest run."""
    attempts: int
    input_tokens: int
    output_tokens: int
    cost_micro_usd: int | None = None
    """What the run cost on an API-key backend; null when no attempt reported a cost."""
    phases: list[PhaseLine]
    last_merged: MergedView | None = None
    """The ticket the project's latest finished integration merged."""
    latest_seq: int = 0
    """The newest stored event's ``seq`` (0 if none), read before the rest of this answer."""
    mode: Mode | None = None
    """What ``run`` works through: ``next`` or ``ticket`` (one ticket), ``all``, or ``queue``
    (only the tickets that wait to be unblocked). Null without a run or for an old one."""

    @classmethod
    def of(cls, current: Current, latest_seq: int = 0) -> "CurrentRun":
        usage = current.usage
        return cls(
            project=current.project,
            active=current.active,
            working=current.working,
            run=RunView.of(current.run) if current.run is not None else None,
            attempts=current.attempts,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            cost_micro_usd=usage.cost_micro_usd if usage else None,
            phases=[PhaseLine(id=event_id, text=text) for event_id, text in current.phases],
            last_merged=MergedView.of(current.last_merged) if current.last_merged else None,
            latest_seq=latest_seq,
            mode=current.mode,
        )


class Discarded(BaseModel):
    ticket_id: str
    status: Literal["ready"] = "ready"


FailureKind = Literal[
    "install",
    "format",
    "lint",
    "test",
    "coverage",
    "file_size",
    "secret_scan",
    "test_guard",
    "smoke",
    "ui_shell",
    "acceptance",
    "bug_proof",
    "review",
    "agent_error",
    "usage_limited",
    "provider_overloaded",
    "policy_denied",
    "merge_conflict",
    "lockfile_edited",
    "unknown",
]


class AttemptFailure(BaseModel):
    """What a failed attempt failed on (T71)."""

    kind: FailureKind
    """The class of its first failure in run order."""
    failed: list[str]
    """Everything that failed, in run order: gate names, ``item N``, an outcome, a command."""
    fingerprint: str
    stop: Literal["no_progress"] | None = None
    """``no_progress``: it failed like the attempt before it, so the ticket stopped."""

    @classmethod
    def of(cls, data: dict[str, Any] | None) -> "AttemptFailure | None":
        return None if data is None else cls(**{**data, "kind": data["class"]})


class AttemptRepair(BaseModel):
    """The project's formatter, run by SpoolHQ on the attempt instead of a retry (T71)."""

    command: str
    status: str
    """The formatter's gate status, or ``refused`` when it isn't a declared command."""
    files: list[str] = []
    """What it changed, committed on the attempt."""
    refused: str | None = None
    gates_passed: bool


class AttemptLock(BaseModel):
    """The attempt's dependencies and what SpoolHQ did about them (T97)."""

    status: Literal[
        "lockfile_edited",
        "unpinned",
        "no_lock_command",
        "awaiting_approval",
        "approved",
        "declined",
        "lock_failed",
        "locked",
        "restored",
        "cargo_restored",
    ]
    summary: str
    """One line: what happened, the dependencies, files, approver and SpoolHQ's commit."""
    dependencies: list[dict[str, str | None]] = []
    """Each change: ``manifest``, ``name``, ``before`` and ``after`` (``None``: absent)."""
    files: list[str] = []
    commit: str | None = None
    """SpoolHQ's own commit (author SpoolHQ), apart from the agent's attempt commits."""
    approved_by: str | None = None
    command: str | None = None

    @classmethod
    def of(cls, data: dict[str, Any] | None) -> "AttemptLock | None":
        if data is None:
            return None
        fields = {key: data[key] for key in cls.model_fields if key in data and key != "summary"}
        return cls(**fields, summary=describe_lock(data))


class FailedCommandView(BaseModel):
    command: str
    exit_code: int | None
    """None when the backend reports no exit code in a field."""


class InterruptedCommandView(BaseModel):
    command: str
    exit_code: int
    """Above 128: a signal ended the command before it finished (T75)."""
    duration_s: float | None
    """On SpoolHQ's clock; None when the backend sent no start event."""


class AttemptCommands(BaseModel):
    """The agent's commands that failed, those a signal interrupted (T75), and those a
    backend reported refusing in a structured field (T98). A failure is never shown as a
    denial, and an interrupted command is neither."""

    failed: list[FailedCommandView]
    interrupted: list[InterruptedCommandView] = []
    denied: list[str]
    warnings: list[str] = []
    """What a person should know: the project's checks couldn't run for the agent (T128)."""

    @classmethod
    def of(cls, data: dict[str, Any] | None) -> "AttemptCommands | None":
        if data is None:
            return None
        failed = [
            FailedCommandView(**{k: e.get(k) for k in ("command", "exit_code")})
            for e in data["failed"]
        ]
        interrupted = [InterruptedCommandView(**e) for e in data.get("interrupted", [])]
        return cls(
            failed=failed,
            interrupted=interrupted,
            denied=list(data["denied"]),
            warnings=data.get("warnings", []),
        )


class AttemptView(BaseModel):
    number: int
    """Counts per ticket across its runs; the artifact URL uses it."""
    kind: str
    status: str
    """The verdict: ``gates_failed``, ``changes_requested``, ``approved``, ``needs_human``…"""
    backend: str | None
    model: str | None
    input_tokens: int
    output_tokens: int
    cost_micro_usd: int | None
    started_at: str
    ended_at: str | None
    failure: AttemptFailure | None = None
    repair: AttemptRepair | None = None
    lock: AttemptLock | None = None
    commands: AttemptCommands | None = None
    never_started: bool = False
    """It failed before its agent could start (T126): no retry was used."""

    @classmethod
    def of(cls, attempt: Attempt) -> "AttemptView":
        return cls(
            number=attempt.number,
            kind=attempt.kind.value,
            status=attempt.status.value,
            backend=attempt.backend,
            model=attempt.model,
            input_tokens=attempt.input_tokens,
            output_tokens=attempt.output_tokens,
            cost_micro_usd=attempt.cost_micro_usd,
            started_at=attempt.started_at,
            ended_at=attempt.ended_at,
            failure=AttemptFailure.of(attempt.failure),
            repair=AttemptRepair(**attempt.repair) if attempt.repair else None,
            lock=AttemptLock.of(attempt.lock),
            commands=AttemptCommands.of(attempt.commands),
            never_started=attempt.never_started,
        )


class ChangeView(BaseModel):
    what: str
    """``item 3``, ``case "rows link"``, ``unblock note`` or ``work sent back``."""
    before: str | None
    after: str | None
    """Null: withdrawn."""


class ResolutionView(BaseModel):
    """One time the block resolver acted on the ticket (T95)."""

    run_id: int
    attempt: int
    """The attempt whose failure blocked the ticket."""
    status: Literal["applied", "declined", "refused", "failed"]
    """Only ``applied`` did anything: it changed the ticket, wrote a note or sent the work back."""
    block: str
    reason: str
    changes: list[ChangeView]
    commit: str | None
    """Its own commit on the ticket's branch; null for a note, which changes no file."""
    ignored: list[str]

    @classmethod
    def of(cls, found: Resolution) -> "ResolutionView":
        data = asdict(found)
        return cls(**{name: data[name] for name in cls.model_fields})


class UnverifiedView(BaseModel):
    """A "Done when" item the review could not verify, in a run that went on without it."""

    index: int
    item: str
    reason: str


class RunDetail(RunView):
    attempts: list[AttemptView]
    resolutions: list[ResolutionView] = []
    """What the block resolver did to the run's ticket, in this run or an earlier one."""
    unverified: list[UnverifiedView] = []
    """The items ``unverified_items`` in ``run.unattended_allow`` let it merge with (T114)."""


class RunRow(RunView):
    """A run in the history list, with its attempts summed up."""

    attempts: int
    last_attempt: int | None
    """The newest attempt's number (per ticket), for its artifacts and events."""
    backend: str | None
    """The newest attempt's backend."""
    tokens: int
    """Input and output tokens of the attempts that reported no cost (subscriptions)."""
    cost_micro_usd: int | None
    """The cost of the attempts on an API-key backend; null when none reported one."""


class RunList(BaseModel):
    items: list[RunRow]
    """Newest first."""
    next_cursor: str | None
    """Pass it as ``cursor`` for the next page; null on the last page."""

    @classmethod
    def of(cls, page: RunPage) -> "RunList":
        none = RunStats()
        items = [
            RunRow(**RunView.of(run).model_dump(), **asdict(page.stats.get(run.id, none)))
            for run in page.runs
        ]
        return cls(items=items, next_cursor=page.next_cursor)


class KeptView(BaseModel):
    """What a cancelled or discarded ticket's branch had and the default branch lacks."""

    ticket_id: str
    run_id: int
    ref: str
    """The local ref that keeps it: ``git switch -c <name> <ref>`` makes it a branch."""
    commit: str
    commits: int
    how: How
    kept_at: str


class KeptList(BaseModel):
    items: list[KeptView]
    """Newest first."""


class FollowUpList(BaseModel):
    items: list[FollowUp]
    """Newest merge first."""


class Shutdown(BaseModel):
    cancelled: list[RunView]
    """The runs the shutdown cancelled, as they ended."""

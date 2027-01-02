"""Statuses, kinds and the frozen records the run log returns."""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from spoolhq.core.tokens import weighted_tokens


class RunStatus(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    """Waiting for a subscription usage limit to reset."""
    AWAITING_APPROVAL = "awaiting_approval"
    """A PR or local approval is pending; survives restarts."""
    DONE = "done"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL_RUN_STATUSES


TERMINAL_RUN_STATUSES = frozenset(
    {RunStatus.DONE, RunStatus.BLOCKED, RunStatus.CANCELLED, RunStatus.INTERRUPTED}
)


class RunKind(StrEnum):
    TICKET = "ticket"
    PLAN = "plan"
    """The planner turning the spec into draft tickets; its ``ticket_id`` is ``plan``."""
    DRAFT = "draft"
    """The planner drafting tickets from a request, writing none; ``ticket_id`` ``draft``."""
    DESCRIBE = "describe"
    """The planner describing an existing project from its code (T141)."""
    AUDIT = "audit"
    """Measuring what is wrong with the code (T151); no agent."""


PLAN_RUN_ID = "plan"
"""The ``ticket_id`` of every plan run, and the folder of its attempts (``runs/plan/``)."""
DRAFT_RUN_ID = "draft"
"""The same for draft runs (``runs/draft/``)."""
DESCRIBE_RUN_ID = "describe"
"""The same for description runs (``runs/describe/``)."""
AUDIT_RUN_ID = "audit"
"""The same for audits (``runs/audit/``)."""
UNBLOCKED_BY_USER = "unblocked by the user"
"""The ``message`` of the ``log`` event a person's unblock leaves, with its ``user_note``."""
REJECTED_BY_USER = "rejected by the user"
"""The same for a person's rejection of a waiting ticket."""
AGENT_RUN_IDS = frozenset({PLAN_RUN_ID, DRAFT_RUN_ID, DESCRIBE_RUN_ID, AUDIT_RUN_ID})
"""The ``ticket_id`` of the runs that aren't a ticket's."""


class AttemptKind(StrEnum):
    INITIAL = "initial"
    GATE_RETRY = "gate_retry"
    REVIEW_RETRY = "review_retry"
    CONFLICT_RETRY = "conflict_retry"
    PR_CHANGES = "pr_changes"
    LOCK = "lock"
    """No agent: SpoolHQ locks dependencies a person approved, then gates and review (T97)."""
    PLAN = "plan"
    DRAFT = "draft"
    DESCRIBE = "describe"
    AUDIT = "audit"


class AttemptStatus(StrEnum):
    RUNNING = "running"
    GATES_FAILED = "gates_failed"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    NEEDS_HUMAN = "needs_human"
    CONFLICT = "conflict"
    ERROR = "error"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class EventKind(StrEnum):
    RUN_STARTED = "run.started"
    RUN_STATUS = "run.status"
    RUN_INTERRUPTED = "run.interrupted"
    RUN_PHASE = "run.phase"
    ATTEMPT_STARTED = "attempt.started"
    ATTEMPT_FINISHED = "attempt.finished"
    ATTEMPT_REPAIR = "attempt.repair"
    """SpoolHQ ran the project's formatter on the attempt (T71): ``command``, ``files``."""
    ATTEMPT_LOCK = "attempt.lock"
    """SpoolHQ's handling of the attempt's dependencies (T97): the ``Attempt.lock`` record."""
    AGENT_STARTED = "agent.started"
    """An agent of the attempt started (T176): ``role``, ``model``, and the ``effort`` asked
    for, None for the model's default."""
    AGENT_MESSAGE = "agent.message"
    AGENT_TOOL_CALL = "agent.tool_call"
    AGENT_FILE_EDIT = "agent.file_edit"
    AGENT_USAGE = "agent.usage"
    AGENT_TOOL_RESULT = "agent.tool_result"
    AGENT_DENIED = "agent.denied"
    AGENT_WARNING = "agent.warning"
    AGENT_RATE_LIMIT = "agent.rate_limit"
    STEP = "step"
    """A step of the run started or ended: ``{"step", "state", "attempt"}``."""
    GATE_RESULT = "gate.result"
    REVIEW_VERDICT = "review.verdict"
    LOG = "log"
    INTEGRATE = "integrate"
    COVERAGE_RESET = "coverage.reset"
    """A person lowered the coverage mark (``spool coverage reset``), never a run."""
    POLICY_DECISION = "policy.decision"
    ACCEPTANCE_WITHDRAWN = "acceptance.withdrawn"
    """A case a case rule refuses doesn't run (T94): ``ticket``, ``case``, ``item``,
    ``reason``, ``user_edited``."""
    RESOLUTION = "resolution"
    """The block resolver acted on a blocked ticket (T95): what it changed, before and
    after, or why nothing changed (``runloop/resolutions.py``)."""
    TRACKER_FAILED = "tracker.failed"
    """A tracker action failed for good: ``{"action", "ticket_id", "error"}`` (T24)."""


@dataclass(frozen=True)
class Run:
    """One execution of the loop for one ticket, from being picked until it ends."""

    id: int
    ticket_id: str
    status: RunStatus
    reason: str | None
    daemon_instance: str
    started_at: str
    ended_at: str | None
    progress_note: str | None = None
    """The progress entry of the implementer's latest run note, written at merge (T45)."""
    reset_at: str | None = None
    """When a run paused by a usage limit may resume; ``None`` otherwise."""
    kind: RunKind = RunKind.TICKET
    pr_number: int | None = None
    """The pull request the run's work was delivered as (GitHub delivery, T17)."""
    pr_url: str | None = None
    pr_branch: str | None = None
    """The pull request's branch on GitHub, ``spoolhq/<ticket_id>-<slug>``."""
    policy: dict[str, Any] | None = None
    """The latest merge-policy decision (T18): ``mode`` and ``rules`` (``rule``, ``detail``)."""
    decisions: list[dict[str, str]] | None = None
    """The latest run note's decisions (``area``, ``title``, ``text``), written at merge."""
    progress_summary: str | None = None
    """The latest run note's summary of at most 80 words, PROGRESS.md's entry (T64)."""


@dataclass(frozen=True)
class Attempt:
    """One implementer pass inside a run, with its gates and review.

    ``number`` counts per ticket across all its runs; ``dir`` is the attempt folder
    relative to the workspace (``runs/T04/003``), which ``workspace`` locates.
    """

    id: int
    run_id: int
    ticket_id: str
    number: int
    kind: AttemptKind
    status: AttemptStatus
    dir: str
    backend: str | None
    model: str | None
    input_tokens: int
    output_tokens: int
    cost_micro_usd: int | None
    started_at: str
    ended_at: str | None
    workspace: Path = field(repr=False, compare=False)
    cache_read_tokens: int = 0
    """The part of ``input_tokens`` read from the prompt cache."""
    prompt_sha256: str | None = None
    """The SHA-256 of the attempt's ``prompt.md``; ``None`` before it is written."""
    failure: dict[str, Any] | None = None
    """What it failed on (T71): ``class``, ``failed``, ``fingerprint``, maybe ``stop``."""
    repair: dict[str, Any] | None = None
    """The formatter SpoolHQ ran on it (T71): ``command``, ``files``, ``gates_passed``."""
    lock: dict[str, Any] | None = None
    """The dependencies it changed and what SpoolHQ did about them (T97): ``status``,
    ``dependencies``, and once locked ``command``, ``files``, ``commit``."""
    commands: dict[str, Any] | None = None
    """The agent's ``failed`` and genuinely ``denied`` commands (T98), ``runloop/commands.py``."""

    @property
    def agent_started(self) -> bool:
        """Its prompt was written, which is right before the agent starts; one from before
        prompts were recorded has only its tokens."""
        return self.prompt_sha256 is not None or self.input_tokens + self.output_tokens > 0

    @property
    def never_started(self) -> bool:
        """It failed before its agent could start (T126). A ``lock`` attempt has no agent; one
        that locked went on to the gates."""
        locked = self.kind is AttemptKind.LOCK and (self.lock or {}).get("status") == "locked"
        return self.status is AttemptStatus.ERROR and not self.agent_started and not locked


@dataclass(frozen=True)
class Event:
    """An append-only record; ``id`` increases across the whole workspace."""

    id: int
    run_id: int
    attempt_id: int | None
    ts: str
    kind: EventKind
    payload: dict[str, Any]


@dataclass(frozen=True)
class Usage:
    """Summed tokens and cost; the cost is None when no attempt reported one."""

    input_tokens: int
    output_tokens: int
    cost_micro_usd: int | None
    cache_read_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def weighted_tokens(self) -> int:
        """What ``agents.budget_per_ticket.tokens`` counts: cache reads at a tenth."""
        return weighted_tokens(self.input_tokens, self.output_tokens, self.cache_read_tokens)

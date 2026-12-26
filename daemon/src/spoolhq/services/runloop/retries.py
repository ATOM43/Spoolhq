"""How many attempts a ticket may still take: its gate and review retries, the most reviews
and the cap on attempts per round (T71, T129), and its budget. Retry counters come from the
run's attempt rows, so a resumed run counts the same way; an ``interrupted`` attempt never
counts, nor does one in which no agent started (T126)."""

from collections.abc import Mapping
from typing import Any

from spoolhq.services.projects import Limits
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runs import Attempt, AttemptKind, AttemptStatus, EventKind, RunLog

RETRIES_RESET = "retries_reset_after"
"""Log-event key: retries count only attempts after this attempt id (an unblock)."""
ROUND_STARTS = (AttemptKind.INITIAL, AttemptKind.PR_CHANGES)
"""The attempts a person starts (a run, a rejection, an unblock); the rest are retries."""

REVIEWED = (AttemptStatus.CHANGES_REQUESTED, AttemptStatus.APPROVED, AttemptStatus.NEEDS_HUMAN)
"""How an attempt that reached the reviewer ends."""

Step = Ending | AttemptKind


def _retries(limit: int) -> str:
    return f"{limit} retr{'y' if limit == 1 else 'ies'}"


def made_progress(attempt: Attempt) -> bool:
    """A review sent it back, but found solved all that the review before asked for
    (``failures.review_failure``), so the retry after it is free."""
    return bool((attempt.failure or {}).get("progress"))


def retry_or_block(ctx: RunContext, kind: AttemptKind, what: str, detail: str = "") -> Step:
    """Start a retry of ``kind`` if the project's limits allow another, else block. A review
    retry is free after a review that was progress, but ``most_reviews`` ends every round."""
    limits, reviewing = ctx.project.limits, kind is AttemptKind.REVIEW_RETRY
    limit = limits.review_retries if reviewing else limits.gate_retries
    attempts = ctx.run_log.list_attempts(ctx.run.id)
    free = reviewing and made_progress(attempts[-1])
    if not free and retries_used(ctx.run_log, ctx.run.id, kind) >= limit:
        suffix = f": {detail}" if detail else ""
        return Ending(EndKind.BLOCKED, f"{what} after {_retries(limit)}{suffix}")
    reviewed = [a for a in this_round(attempts) if a.status in REVIEWED]
    if not reviewing or len(reviewed) < most_reviews(limits):
        return kind
    reason = f"{what} after {len(reviewed)} reviews"
    if all(made_progress(attempt) for attempt in reviewed[1:]):
        return Ending(
            EndKind.BLOCKED,
            f"{reason}; each solved what the one before asked for, but found something new",
        )
    return Ending(EndKind.BLOCKED, f"{reason} (limits.max_reviews)")


def record_unblock(
    run_log: RunLog, run_id: int, message: str, note: Mapping[str, str | None], *, reset: bool
) -> None:
    """The event an unblock leaves for the next ``pr_changes`` attempt: its ``note``, and
    with ``reset`` the run's full gate and review retries again."""
    attempts = run_log.list_attempts(run_id)
    payload: dict[str, Any] = {"message": message, **note}
    if reset and attempts:
        payload[RETRIES_RESET] = attempts[-1].id
    run_log.append_event(run_id, EventKind.LOG, payload)


def retries_used(run_log: RunLog, run_id: int, kind: AttemptKind) -> int:
    """The run's ``kind`` retries so far, counted from its latest unblock that reset them. A
    review retry after a review that was progress isn't one of them (T129)."""
    after = 0
    for event in run_log.events_since(0, run_id=run_id, limit=100_000):
        reset = event.payload.get(RETRIES_RESET) if event.kind is EventKind.LOG else None
        if isinstance(reset, int):
            after = reset
    used, free = 0, False
    for attempt in run_log.list_attempts(run_id):
        if (
            attempt.id > after
            and attempt.kind is kind
            and attempt.agent_started
            and attempt.status is not AttemptStatus.INTERRUPTED
            and not (free and kind is AttemptKind.REVIEW_RETRY)
        ):
            used += 1
        if attempt.status is AttemptStatus.CHANGES_REQUESTED:
            free = made_progress(attempt)
    return used


def over_budget(ctx: RunContext) -> str | None:
    """Why the ticket's budget (``agents.budget_per_ticket``) is used up, or None."""
    budget = ctx.project.agents.budget_per_ticket
    if budget is None:
        return None
    usage = ctx.run_log.run_usage(ctx.run.id)
    if budget.tokens is not None and usage.weighted_tokens >= budget.tokens:
        return f"budget used up: {usage.weighted_tokens:,} of {budget.tokens:,} weighted tokens"
    if budget.usd is not None and usage.cost_micro_usd is not None:
        spent = usage.cost_micro_usd / 1_000_000
        if spent >= budget.usd:
            return f"budget used up: ${spent:,.2f} of ${budget.usd:,.2f}"
    return None


def most_reviews(limits: Limits) -> int:
    """The most reviews of one round: ``max_reviews``, but never fewer than the review retries
    allow. Without review retries the first rejection ends the round, so it is one."""
    if limits.review_retries == 0:
        return 1
    return max(limits.max_reviews, 1 + limits.review_retries)


def max_attempts(ctx: RunContext) -> int:
    """The most attempts one round takes: one for each review, and every gate retry."""
    return most_reviews(ctx.project.limits) + ctx.project.limits.gate_retries


def this_round(attempts: list[Attempt]) -> list[Attempt]:
    """The attempts since the newest one a person started, that one included; an
    ``interrupted`` attempt never counts, nor one without an agent."""
    counted = [a for a in attempts if a.status is not AttemptStatus.INTERRUPTED]
    start = max((i for i, a in enumerate(counted) if a.kind in ROUND_STARTS), default=0)
    return [a for a in counted[start:] if a.agent_started]


def attempts_used_up(ctx: RunContext, kind: AttemptKind) -> str | None:
    """Why a ``kind`` retry may not start: the round already ran ``max_attempts``. Only
    the conflict retry could go past it otherwise (it has no counter of its own)."""
    if kind in ROUND_STARTS:
        return None
    used = len(this_round(ctx.run_log.list_attempts(ctx.run.id)))
    cap = max_attempts(ctx)
    if used < cap:
        return None
    reviews = most_reviews(ctx.project.limits)
    most = f"{reviews} review{'' if reviews == 1 else 's'}"
    return f"attempts used up: {used} of {cap} ({most} + {_retries(cap - reviews)} after gates)"

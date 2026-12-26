"""How many attempts a ticket may still take: its gate and review retries, and the cap
on attempts per round (T71), and its budget. Retry counters come from the run's attempt rows, so a
resumed run counts the same way; an ``interrupted`` attempt never counts, nor does one in
which no agent started (T126)."""

from typing import Any

from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runs import Attempt, AttemptKind, AttemptStatus, EventKind, RunLog

RETRIES_RESET = "retries_reset_after"
"""Log-event key: retries count only attempts after this attempt id (an unblock)."""
ROUND_STARTS = (AttemptKind.INITIAL, AttemptKind.PR_CHANGES)
"""The attempts a person starts (a run, a rejection, an unblock); the rest are retries."""

Step = Ending | AttemptKind


def _retries(limit: int) -> str:
    return f"{limit} retr{'y' if limit == 1 else 'ies'}"


def retry_or_block(ctx: RunContext, kind: AttemptKind, what: str, detail: str = "") -> Step:
    """Start a retry of ``kind`` if the project's limit allows another, else block."""
    limits = ctx.project.limits
    limit = limits.gate_retries if kind is AttemptKind.GATE_RETRY else limits.review_retries
    if retries_used(ctx.run_log, ctx.run.id, kind) < limit:
        return kind
    suffix = f": {detail}" if detail else ""
    return Ending(EndKind.BLOCKED, f"{what} after {_retries(limit)}{suffix}")


def record_unblock(
    run_log: RunLog, run_id: int, message: str, note: dict[str, str], *, reset: bool
) -> None:
    """The event an unblock leaves for the next ``pr_changes`` attempt: its ``note``, and
    with ``reset`` the run's full gate and review retries again."""
    attempts = run_log.list_attempts(run_id)
    payload: dict[str, Any] = {"message": message, **note}
    if reset and attempts:
        payload[RETRIES_RESET] = attempts[-1].id
    run_log.append_event(run_id, EventKind.LOG, payload)


def retries_used(run_log: RunLog, run_id: int, kind: AttemptKind) -> int:
    """The run's ``kind`` retries so far, counted from its latest unblock that reset them."""
    after = 0
    for event in run_log.events_since(0, run_id=run_id, limit=100_000):
        reset = event.payload.get(RETRIES_RESET) if event.kind is EventKind.LOG else None
        if isinstance(reset, int):
            after = reset
    return sum(
        1
        for attempt in run_log.list_attempts(run_id)
        if attempt.id > after
        and attempt.kind is kind
        and attempt.agent_started
        and attempt.status is not AttemptStatus.INTERRUPTED
    )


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


def max_attempts(ctx: RunContext) -> int:
    """The most attempts one round takes: the first, then every gate and review retry."""
    return 1 + ctx.project.limits.gate_retries + ctx.project.limits.review_retries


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
    return f"attempts used up: {used} of {cap} (1 + gate_retries + review_retries)"

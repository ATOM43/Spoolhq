"""How a run stops: another thread asked for it, or its agent didn't complete."""

import json
from datetime import UTC, datetime, timedelta

from spoolhq.services.agents import BackendUnavailableError, Outcome, UnsafeSandboxError
from spoolhq.services.runloop import outage
from spoolhq.services.runloop.failures import FailureClass, classify_agent, overloaded, reject
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.retries import Step, retry_or_block
from spoolhq.services.runs import (
    ArtifactName,
    Attempt,
    AttemptKind,
    AttemptStatus,
    record_failure,
    write_artifact,
)

UNSAFE = "SpoolHQ can't start its agents safely"
EARLY_STOPS = (Outcome.TIMED_OUT, Outcome.MAX_TURNS, Outcome.BUDGET_EXHAUSTED)


def interrupted(ctx: RunContext, attempt: Attempt | None) -> Ending | None:
    """Stop between steps if another thread asked for it.

    A daemon shutdown sets ``stop`` and ``cancel`` (to stop the agent at once), so
    ``stop`` is checked first: the run is left for startup recovery, not torn down.
    """
    flags = ctx.flags
    if flags.stop.is_set():
        status, ending = AttemptStatus.INTERRUPTED, Ending(EndKind.STOPPED)
    elif flags.cancel.is_set():
        status, ending = AttemptStatus.CANCELLED, Ending(EndKind.CANCELLED)
    elif flags.pause.is_set():
        status, ending = AttemptStatus.INTERRUPTED, Ending(EndKind.PAUSED, "paused by the user")
    else:
        return None
    if attempt is not None:
        ctx.run_log.finish_attempt(attempt.id, status)
    return ending


def agent_stopped(
    ctx: RunContext,
    attempt: Attempt,
    role: str,
    outcome: Outcome,
    error: str | None,
    reset_at: datetime | None,
    *,
    errored: bool,
) -> Step:
    """Turn an agent run that didn't complete into the run's next step."""
    log = ctx.run_log
    if outcome is Outcome.CANCELLED:
        return interrupted(ctx, attempt) or Ending(EndKind.CANCELLED)
    failure = classify_agent(log, attempt, outcome)
    if errored and failure.cls is not FailureClass.POLICY_DENIED:
        runner = ctx.agents.implementer if role == "implementer" else ctx.agents.reviewer
        if away := outage.provider_lost(runner, f"{role} error: {error or outcome}"):
            if ending := interrupted(ctx, attempt):
                return ending
            log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
            return outage.ending(log, ctx.run.id, away, ctx.clock())
    if outcome is Outcome.USAGE_LIMITED or outcome not in EARLY_STOPS:
        record_failure(log, attempt, failure.record())
    if outcome is Outcome.OVERLOADED:
        return overloaded(ctx, attempt, role)
    cap_h = ctx.project.limits.max_usage_pause_h
    if outcome is Outcome.USAGE_LIMITED and (
        reset_at is not None and reset_at - ctx.clock() > timedelta(hours=cap_h)
    ):
        # Weeks of waiting is a hang, not a pause; a person has to look.
        log.finish_attempt(attempt.id, AttemptStatus.ERROR)
        when = reset_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        return Ending(
            EndKind.BLOCKED,
            f"the {role} hit a usage limit that resets at {when}, more than "
            f"limits.max_usage_pause_h ({cap_h} h) away",
        )
    if outcome is Outcome.USAGE_LIMITED:
        # Paused, not failed: the cut-off attempt never counts against the retries.
        log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
        return Ending(EndKind.PAUSED, f"the {role} hit a usage limit", reset_at)
    if outcome not in EARLY_STOPS:  # error, a policy violation included: never retried
        log.finish_attempt(attempt.id, AttemptStatus.ERROR)
        return Ending(EndKind.BLOCKED, f"{role} error: {error or outcome}")
    if role == "implementer":
        write_artifact(attempt, ArtifactName.GATES, json.dumps({"stopped": outcome.value}))
        return reject(ctx, attempt, AttemptStatus.ERROR, failure) or retry_or_block(
            ctx, AttemptKind.GATE_RETRY, f"implementer stopped ({outcome})"
        )
    write_artifact(attempt, ArtifactName.REVIEW, json.dumps({"stopped": outcome.value}))
    return reject(ctx, attempt, AttemptStatus.CHANGES_REQUESTED, failure) or retry_or_block(
        ctx, AttemptKind.REVIEW_RETRY, f"reviewer stopped ({outcome})"
    )


def agent_lost(
    ctx: RunContext, attempt: Attempt, role: str, exc: BackendUnavailableError
) -> Ending:
    """A backend that went away since the check before the run (T79) pauses it: the
    ``interrupted`` attempt never counts, and there is no resume time, since a person has
    to fix it. So does an egress check that failed: that is SpoolHQ's own fault or the
    sandbox's, never the ticket's (T129)."""
    if ending := interrupted(ctx, attempt):
        return ending
    ctx.run_log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
    if isinstance(exc, UnsafeSandboxError):
        why = str(exc).rstrip().removesuffix(".")
        return Ending(
            EndKind.PAUSED, f"{UNSAFE}: {why}. Fix or update SpoolHQ, then resume the run"
        )
    return Ending(EndKind.PAUSED, f"the {role} can't run: {exc}. Fix it, then resume")

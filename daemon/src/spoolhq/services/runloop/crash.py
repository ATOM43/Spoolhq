"""An internal error in a run: SpoolHQ is broken, not the ticket (T131).

See ``docs/run-loop.md#an-internal-error``.
"""

from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.sandbox import running_attempt
from spoolhq.services.runloop.standing import error_text
from spoolhq.services.runloop.stopping import interrupted
from spoolhq.services.runs import AttemptStatus, EventKind, RunLog, RunStatus, ticket_events

FAULT = "The fault is in SpoolHQ, not in the ticket"


def internal_error(ctx: RunContext, exc: Exception) -> Ending:
    """Pause the run, as for a failed egress check (T129): the open attempt ends
    ``interrupted``, so it uses no retry and is never compared for progress. The same error
    twice in a row blocks the ticket, or resuming could go round for ever."""
    attempt = running_attempt(ctx)
    if ending := interrupted(ctx, attempt):
        return ending
    if attempt is not None:
        ctx.run_log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
    return stop(ctx.run_log, ctx.ticket_id, exc)


def stop(run_log: RunLog, ticket_id: str, exc: Exception) -> Ending:
    """The same for a ticket that has no context yet, since the error came while it started."""
    # What a retry can't change comes first, so that two stops can be compared.
    error = f"internal error: {error_text(exc)}. {FAULT}"
    if _last_stop(run_log, ticket_id).startswith(error):
        return Ending(
            EndKind.BLOCKED,
            f"{error}. It came twice in a row, so resuming doesn't help: update or fix SpoolHQ, "
            "then unblock the ticket",
        )
    return Ending(EndKind.PAUSED, f"{error}. Update or fix SpoolHQ, then resume the run")


def _last_stop(run_log: RunLog, ticket_id: str) -> str:
    """Why the ticket last stopped, over all its runs."""
    for event in reversed(ticket_events(run_log, ticket_id, [EventKind.RUN_STATUS])):
        if event.payload["to"] != RunStatus.RUNNING:
            return str(event.payload.get("reason") or "")
    return ""

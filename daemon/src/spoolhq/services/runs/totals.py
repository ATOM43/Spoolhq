"""A workspace's totals for Home: usage over every attempt, the latest activity, and the
step a run is on."""

import json
from dataclasses import dataclass
from typing import Literal, get_args

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import UNBLOCKED_BY_USER, EventKind

Mark = Literal["resolver", "unverified", "unblocked", "review_fixed"]
"""Who stepped in on a ticket (T116), in the order the list shows them."""
_MARKS = """
SELECT 'resolver', runs.ticket_id FROM events JOIN runs ON runs.id = events.run_id
WHERE events.kind = 'resolution' AND json_extract(events.payload, '$.status') = 'applied'
UNION
SELECT 'unblocked', runs.ticket_id FROM events JOIN runs ON runs.id = events.run_id
WHERE events.kind = 'log' AND json_extract(events.payload, '$.message') = ?
UNION
SELECT 'unverified', runs.ticket_id FROM runs, json_each(runs.policy, '$.waived') AS hit
WHERE runs.status = 'done' AND json_extract(hit.value, '$.rule') = 'unverified_items'
UNION
SELECT 'review_fixed', runs.ticket_id FROM attempts JOIN runs ON runs.id = attempts.run_id
WHERE runs.status = 'done' AND attempts.status = 'changes_requested'
AND COALESCE(json_extract(attempts.failure, '$.class'), 'review') = 'review'
"""
"""A discarded run counts for the first two. An attempt whose reviewer stopped early is
``changes_requested`` too, with another class; before T71 there was none."""


@dataclass(frozen=True)
class Totals:
    tokens: int
    """Tokens of the attempts that reported no cost (subscription backends)."""
    cost_micro_usd: int | None
    """The summed cost of the attempts that reported one (API-key backends); None if none."""
    last_activity: str | None
    """The latest event's timestamp; None before the first event."""


def project_totals(run_log: RunLog) -> Totals:
    with run_log._reading() as conn:
        tokens, cost = conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN cost_micro_usd IS NULL "
            "THEN input_tokens + output_tokens ELSE 0 END), 0), SUM(cost_micro_usd) "
            "FROM attempts"
        ).fetchone()
        last = conn.execute("SELECT ts FROM events ORDER BY id DESC LIMIT 1").fetchone()
    return Totals(int(tokens), cost, last[0] if last else None)


def latest_phase(run_log: RunLog, run_id: int) -> str | None:
    """The ``phase`` of the run's latest ``run.phase`` event (``implement``, ``gates``, …)."""
    with run_log._reading() as conn:
        row = conn.execute(
            "SELECT payload FROM events WHERE run_id = ? AND kind = ? ORDER BY id DESC LIMIT 1",
            (run_id, EventKind.RUN_PHASE.value),
        ).fetchone()
    if row is None:
        return None
    phase = json.loads(row[0]).get("phase")
    return phase if isinstance(phase, str) else None


@dataclass(frozen=True)
class TicketActivity:
    """What the run log holds about one ticket, for its row in the Tickets tab."""

    attempts: int
    tokens: int
    """As in ``Totals``: attempts without a cost."""
    cost_micro_usd: int | None
    run_id: int | None
    """The ticket's latest run."""
    reason: str | None
    """That run's reason (why it is blocked or waits for approval)."""
    marks: tuple[Mark, ...] = ()


def ticket_activity(run_log: RunLog) -> dict[str, TicketActivity]:
    """Every ticket with at least one run, by id (plan runs left out)."""
    with run_log._reading() as conn:
        usage = {
            row[0]: row[1:]
            for row in conn.execute(
                "SELECT ticket_id, COUNT(*), COALESCE(SUM(CASE WHEN cost_micro_usd IS NULL "
                "THEN input_tokens + output_tokens ELSE 0 END), 0), SUM(cost_micro_usd) "
                "FROM attempts GROUP BY ticket_id"
            )
        }
        latest = conn.execute(
            "SELECT ticket_id, id, reason FROM runs "
            "WHERE id IN (SELECT MAX(id) FROM runs WHERE kind = 'ticket' GROUP BY ticket_id)"
        ).fetchall()
        marked = set(conn.execute(_MARKS, (UNBLOCKED_BY_USER,)))
    found = {}
    for ticket_id, run_id, reason in latest:
        attempts, tokens, cost = usage.get(ticket_id, (0, 0, None))
        marks = tuple(mark for mark in get_args(Mark) if (mark, ticket_id) in marked)
        found[ticket_id] = TicketActivity(int(attempts), int(tokens), cost, run_id, reason, marks)
    return found

"""The tickets that wait to be unblocked and what a run works through (T130), both kept as
events, so they survive a restart. A blocked run's place in the queue is its latest
``unblock_queue`` value; a run's mode is its latest ``run_mode``."""

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import EventKind, RunStatus

UNBLOCK_QUEUE = "unblock_queue"
"""Event key: the note and the reset of a queued unblock, null once it left the queue."""
RUN_MODE = "run_mode"
"""Event key: what the run belongs to (``runloop.model.Mode``)."""


@dataclass(frozen=True)
class QueuedUnblock:
    note: str
    reset_retries: bool


def queued_unblocks(run_log: RunLog) -> dict[str, QueuedUnblock]:
    """Every queued ticket by id: its latest run is blocked and still in the queue."""
    with run_log._reading() as conn:
        rows = conn.execute(
            "SELECT runs.ticket_id, events.payload FROM runs "
            "JOIN events ON events.run_id = runs.id "
            "WHERE runs.status = ? AND events.kind = ? "
            "AND runs.id IN (SELECT MAX(id) FROM runs WHERE kind = 'ticket' GROUP BY ticket_id) "
            "AND json_type(events.payload, '$.' || ?) IS NOT NULL ORDER BY events.id",
            (RunStatus.BLOCKED.value, EventKind.LOG.value, UNBLOCK_QUEUE),
        ).fetchall()
    latest = {ticket_id: json.loads(payload)[UNBLOCK_QUEUE] for ticket_id, payload in rows}
    return {ticket_id: QueuedUnblock(**said) for ticket_id, said in latest.items() if said}


def queue_unblocks(run_log: RunLog, runs: Mapping[int, str], unblock: QueuedUnblock) -> None:
    """Put the blocked ``runs`` (id to ticket) in the queue, all or none. A ticket that is
    in it already gets the new note. ValueError when the note is too large for an event."""
    with run_log.transaction() as tx:
        for run_id, ticket_id in runs.items():
            message = f"{ticket_id} waits for its turn to be unblocked"
            payload = {"message": message, UNBLOCK_QUEUE: asdict(unblock)}
            tx.append_event(run_id, EventKind.LOG, payload)


def leave_queue(run_log: RunLog, run_id: int, message: str) -> None:
    run_log.append_event(run_id, EventKind.LOG, {"message": message, UNBLOCK_QUEUE: None})


def run_mode(run_log: RunLog, run_id: int) -> str | None:
    """The run's mode; None for a run from before T130."""
    with run_log._reading() as conn:
        row = conn.execute(
            "SELECT json_extract(payload, '$.' || ?) AS mode FROM events "
            "WHERE run_id = ? AND kind IN (?, ?) AND mode IS NOT NULL ORDER BY id DESC LIMIT 1",
            (RUN_MODE, run_id, EventKind.RUN_PHASE.value, EventKind.LOG.value),
        ).fetchone()
    return None if row is None else str(row[0])

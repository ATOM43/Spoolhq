"""How runs and events are stored in ``state.db``: the columns, rows and payloads."""

import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from spoolhq.services.runs import db
from spoolhq.services.runs.db import Clock
from spoolhq.services.runs.model import Event, EventKind, Run, RunKind, RunStatus

MAX_PAYLOAD_BYTES = 128 * 1024
"""A user's note of 20,000 characters fits, whatever they are (T175)."""

RUN_COLUMNS = (
    "id, ticket_id, status, reason, daemon_instance, started_at, ended_at, progress_note, "
    "reset_at, kind, pr_number, pr_url, pr_branch, policy, decisions, progress_summary"
)
_LEFT_OPEN = (
    "status = 'running' AND ((SELECT runs.status FROM runs WHERE runs.id = attempts.run_id) "
    "IN ('done', 'blocked', 'cancelled', 'interrupted') OR EXISTS (SELECT 1 FROM attempts AS "
    "later WHERE later.run_id = attempts.run_id AND later.number > attempts.number))"
)
"""An attempt that an internal error left open before T131: its run has ended, or went on
with another attempt. It is read as ``interrupted`` and as ended with its run."""
ATTEMPT_COLUMNS = (
    "id, run_id, ticket_id, number, kind, "  # noqa: S608 - constant text
    f"CASE WHEN {_LEFT_OPEN} THEN 'interrupted' ELSE status END, "
    "dir, backend, model, input_tokens, output_tokens, cost_micro_usd, started_at, "
    f"CASE WHEN {_LEFT_OPEN} THEN (SELECT runs.ended_at FROM runs WHERE runs.id = attempts.run_id) "
    "ELSE ended_at END, cache_read_tokens, prompt_sha256, "
    "failure, repair, lock, commands"
)
EVENT_COLUMNS = "id, run_id, attempt_id, ts, kind, payload"


def encode_payload(payload: Any) -> str:
    """The payload as compact JSON; ValueError if it is not a JSON-serialisable dict
    or is larger than MAX_PAYLOAD_BYTES once encoded."""
    if not isinstance(payload, dict):
        raise ValueError(f"event payload must be a dict, got {type(payload).__name__}")
    try:
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"event payload is not JSON-serialisable: {exc}") from exc
    size = len(text.encode("utf-8"))
    if size > MAX_PAYLOAD_BYTES:
        raise ValueError(
            f"event payload is {size} bytes, over the {MAX_PAYLOAD_BYTES}-byte limit; "
            "put large content in the attempt's files"
        )
    return text


def event_kind(kind: EventKind | str) -> EventKind:
    try:
        return EventKind(kind)
    except ValueError:
        known = ", ".join(k.value for k in EventKind)
        raise ValueError(f"unknown event kind {kind!r}; expected one of {known}") from None


def fetch_run(conn: sqlite3.Connection, run_id: int) -> Run:
    """The run with ``run_id``, read on ``conn``; KeyError if there is none."""
    row = conn.execute(f"SELECT {RUN_COLUMNS} FROM runs WHERE id = ?", (run_id,)).fetchone()  # noqa: S608 - constant columns
    if row is None:
        raise KeyError(f"run {run_id} not found")
    return to_run(row)


def to_run(row: tuple[Any, ...]) -> Run:
    return Run(
        id=row[0],
        ticket_id=row[1],
        status=RunStatus(row[2]),
        reason=row[3],
        daemon_instance=row[4],
        started_at=row[5],
        ended_at=row[6],
        progress_note=row[7],
        reset_at=row[8],
        kind=RunKind(row[9]),
        pr_number=row[10],
        pr_url=row[11],
        pr_branch=row[12],
        policy=json.loads(row[13]) if row[13] is not None else None,
        decisions=json.loads(row[14]) if row[14] is not None else None,
        progress_summary=row[15],
    )


def to_event(row: tuple[Any, ...]) -> Event:
    return Event(
        id=row[0],
        run_id=row[1],
        attempt_id=row[2],
        ts=row[3],
        kind=EventKind(row[4]),
        payload=json.loads(row[5]),
    )


@dataclass
class Transaction:
    """An open write transaction: the connection plus the events to publish on commit."""

    conn: sqlite3.Connection
    clock: Clock
    events: list[Event] = field(default_factory=list)
    _undo: list[Callable[[], object]] = field(default_factory=list)

    def on_rollback(self, undo: Callable[[], object]) -> None:
        """Run ``undo`` if the transaction does not commit (to remove files it made)."""
        self._undo.append(undo)

    def rolled_back(self) -> None:
        for undo in reversed(self._undo):
            undo()

    def now(self) -> str:
        return db.format_ts(self.clock())

    def append_event(
        self,
        run_id: int,
        kind: EventKind | str,
        payload: Mapping[str, Any],
        attempt_id: int | None = None,
    ) -> Event:
        kind = event_kind(kind)
        text = encode_payload(payload)
        ts = self.now()
        cursor = self.conn.execute(
            "INSERT INTO events (run_id, attempt_id, ts, kind, payload) VALUES (?, ?, ?, ?, ?)",
            (run_id, attempt_id, ts, kind.value, text),
        )
        assert cursor.lastrowid is not None  # noqa: S101 - an INSERT always sets it
        event = Event(
            id=cursor.lastrowid,
            run_id=run_id,
            attempt_id=attempt_id,
            ts=ts,
            kind=kind,
            payload=json.loads(text),
        )
        self.events.append(event)
        return event

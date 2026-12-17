"""The coverage high-water mark (T73): the highest total a merged ticket reached.

It has no store of its own. Each merge that raises it says so in its ``integrate`` event,
and the mark is the highest of those: events are append-only, so it can only rise, and
``state.db`` is in the workspace, never in a worktree.
"""

from typing import Any

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import EventKind

MARK = "coverage_mark"
MARK_BEFORE = "coverage_mark_before"


def coverage_mark(run_log: RunLog) -> float | None:
    """The highest mark any merge recorded, or None."""
    with run_log.transaction() as tx:
        row = tx.conn.execute(
            f"SELECT MAX(json_extract(payload, '$.{MARK}')) FROM events WHERE kind = ?",  # noqa: S608 - constant key
            (EventKind.INTEGRATE.value,),
        ).fetchone()
    return None if row[0] is None else float(row[0])


def mark_rise(payload: dict[str, Any]) -> str | None:
    """``99.4% → 99.6%`` from an ``integrate`` event that raised the mark, else None."""
    if payload.get(MARK) is None:
        return None
    before = payload.get(MARK_BEFORE)
    start = "none" if before is None else f"{before:g}%"
    return f"{start} → {payload[MARK]:g}%"

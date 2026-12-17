"""The coverage high-water mark: the best total among a project's most recent merges.

It has no store of its own. Each merge's ``integrate`` event carries the total that
landed, and the mark is the highest of the last ``gates.coverage_window`` of them, so a
stale high ages out. ``reset_mark`` is the only other thing that moves it, and only
``spool coverage reset`` calls it: never a run, a gate or an API route. ``state.db`` is in
the workspace, never in a worktree.
"""

from dataclasses import dataclass
from typing import Any

from spoolhq.services.gates import stored_total
from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import Event, EventKind, RunKind
from spoolhq.services.runs.rows import EVENT_COLUMNS, to_event

COVERAGE = "coverage"
MARK = "coverage_mark"
MARK_BEFORE = "coverage_mark_before"


@dataclass(frozen=True)
class CoverageMark:
    value: float | None
    """None until a ticket merged with a total."""
    merges: int
    """How many merges it is the best of: the window, or fewer while the history is short."""


def merged_totals(run_log: RunLog, window: int) -> list[float]:
    """The totals of the last ``window`` merges that recorded one, newest first.

    History starts at the latest reset, as if the mark it left were a merge; without one,
    at main's total from before T73. T73's own events have only the mark they raised,
    which was the merge's total.
    """
    with run_log._reading() as conn:
        rows = conn.execute(
            f"SELECT {EVENT_COLUMNS} FROM events WHERE kind = ? ORDER BY id DESC LIMIT 1",  # noqa: S608 - constant columns
            (EventKind.COVERAGE_RESET.value,),
        ).fetchall()
        reset = to_event(rows[0]) if rows else None
        totals = [
            float(row[0])
            for row in conn.execute(
                f"SELECT COALESCE(json_extract(payload, '$.{COVERAGE}'), "  # noqa: S608 - constant keys
                f"json_extract(payload, '$.{MARK}')) AS total FROM events "
                "WHERE kind = ? AND id > ? AND total IS NOT NULL ORDER BY id DESC LIMIT ?",
                (EventKind.INTEGRATE.value, reset.id if reset else 0, window),
            )
        ]
    start = reset.payload[MARK] if reset else stored_total(run_log.workspace)
    if start is not None:
        totals.append(float(start))
    return totals[:window]


def coverage_mark(run_log: RunLog, window: int) -> CoverageMark:
    totals = merged_totals(run_log, window)
    return CoverageMark(max(totals, default=None), len(totals))


def has_merged(run_log: RunLog, run_id: int) -> bool:
    """Whether the run's ``integrate`` event is recorded."""
    with run_log._reading() as conn:
        row = conn.execute(
            "SELECT 1 FROM events WHERE run_id = ? AND kind = ? LIMIT 1",
            (run_id, EventKind.INTEGRATE.value),
        ).fetchone()
    return row is not None


def mark_after_reset(totals: list[float]) -> float | None:
    """The mark a reset leaves: the last merge's total or, when that already is the mark,
    none, so the next merge sets it. A reset always lowers it."""
    last = totals[0]
    return last if last < max(totals) else None


def reset_mark(
    run_log: RunLog, before: float, after: float | None, reason: str | None = None
) -> Event:
    """Restart the mark at ``after``. The event goes on the project's latest ticket run,
    since events need one. Only ``spool coverage reset`` may call this."""
    with run_log.transaction() as tx:
        run_id = tx.conn.execute(
            "SELECT MAX(id) FROM runs WHERE kind = ?", (RunKind.TICKET.value,)
        ).fetchone()[0]
        if run_id is None:
            raise ValueError("the project has no runs to record a reset on")
        payload = {MARK: after, MARK_BEFORE: before, "reason": reason}
        return tx.append_event(run_id, EventKind.COVERAGE_RESET, payload)


def mark_resets(run_log: RunLog) -> list[Event]:
    """Every reset of the project's mark, oldest first."""
    with run_log._reading() as conn:
        rows = conn.execute(
            f"SELECT {EVENT_COLUMNS} FROM events WHERE kind = ? ORDER BY id",  # noqa: S608 - constant columns
            (EventKind.COVERAGE_RESET.value,),
        ).fetchall()
    return [to_event(row) for row in rows]


def mark_text(mark: float | None) -> str:
    return "none" if mark is None else f"{mark:g}%"


def mark_move(payload: dict[str, Any]) -> str | None:
    """``99.4% → 99.6%`` from an event that moved the mark, else None."""
    if MARK not in payload:
        return None
    return f"{mark_text(payload.get(MARK_BEFORE))} → {mark_text(payload[MARK])}"


def reset_text(event: Event) -> str:
    """``2026-10-18T09:00:00.000Z  100% → 98.84% (dropped the old importer)``."""
    reason = event.payload.get("reason")
    return f"{event.ts}  {mark_move(event.payload)}" + (f" ({reason})" if reason else "")

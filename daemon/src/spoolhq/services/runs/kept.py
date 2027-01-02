"""Which work of cancelled and discarded tickets a project kept (T131): ``log`` events on
the run the work is from. The commits themselves are refs in the repository."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import Event, EventKind
from spoolhq.services.runs.rows import EVENT_COLUMNS, to_event

UNKEPT = "unkept"
"""Event key: the run's worktree was left because its finished attempts couldn't be kept."""

WORK_KEPT = "finished attempts kept"
"""The message of the event; ``ref``, ``commit``, ``commits`` and ``how`` are in its payload."""
WORK_DROPPED = "kept attempts removed"
"""The message of a later event on the same run; ``ref`` says which."""
How = Literal["cancelled", "discarded"]


@dataclass(frozen=True)
class KeptWork:
    ticket_id: str
    run_id: int
    ref: str
    commit: str
    commits: int
    how: How
    kept_at: str


def record_kept(
    run_log: RunLog, run_id: int, ref: str, commit: str, commits: int, how: How
) -> None:
    payload = {"message": WORK_KEPT, "ref": ref, "commit": commit, "commits": commits, "how": how}
    run_log.append_event(run_id, EventKind.LOG, payload)


def record_left(run_log: RunLog, run_id: int, text: str, *, unkept: bool) -> None:
    """The line that says what of the run's worktree is left, and where."""
    payload = {"phase": "cleanup", "text": text, **({UNKEPT: True} if unkept else {})}
    run_log.append_event(run_id, EventKind.RUN_PHASE, payload)


def has_unkept(run_log: RunLog, run_id: int) -> bool:
    """Whether the run's worktree holds finished attempts that are nowhere else."""
    events = run_log.events_since(0, run_id=run_id, limit=100_000)
    return any(event.payload.get(UNKEPT) for event in events)


def record_dropped(run_log: RunLog, run_id: int, ref: str) -> None:
    run_log.append_event(run_id, EventKind.LOG, {"message": WORK_DROPPED, "ref": ref})


def dropped_refs(events: Iterable[Event]) -> set[str]:
    return {
        event.payload["ref"]
        for event in events
        if event.kind is EventKind.LOG and event.payload.get("message") == WORK_DROPPED
    }


def recorded_kept(run_log: RunLog, ticket_id: str | None = None) -> list[KeptWork]:
    """The work the log says is kept, newest first; its refs may be gone from git."""
    with run_log._reading() as conn:
        rows = conn.execute(
            f"SELECT {EVENT_COLUMNS} FROM events WHERE kind = ? "  # noqa: S608 - constant columns
            "AND json_extract(payload, '$.message') IN (?, ?) ORDER BY id DESC",
            (EventKind.LOG.value, WORK_KEPT, WORK_DROPPED),
        ).fetchall()
        tickets = dict(conn.execute("SELECT id, ticket_id FROM runs").fetchall())
    events = [to_event(row) for row in rows]
    dropped = dropped_refs(events)
    return [
        KeptWork(
            ticket_id=tickets[event.run_id],
            run_id=event.run_id,
            ref=event.payload["ref"],
            commit=event.payload["commit"],
            commits=event.payload["commits"],
            how=event.payload["how"],
            kept_at=event.ts,
        )
        for event in events
        if event.payload["message"] == WORK_KEPT
        and event.payload["ref"] not in dropped
        and ticket_id in (None, tickets[event.run_id])
    ]

"""Crash recovery: runs left active by a daemon that is no longer running.

Only the database changes here. Ticket file statuses are reconciled by the run loop
(T13) and worktrees are cleaned up by T08.
"""

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import AttemptStatus, EventKind, Run, RunStatus
from spoolhq.services.runs.rows import fetch_run

INTERRUPTED_REASON = "the daemon stopped while this run was active"


def recover_interrupted(run_log: RunLog) -> list[Run]:
    """Mark ``running`` runs of other daemon instances ``interrupted``.

    Their ``running`` attempts become ``interrupted`` too, and each run gets one
    ``run.interrupted`` event, all in one transaction. A ``paused`` run only moves to this
    instance, whose run loop takes it back; it isn't in the result. ``awaiting_approval``
    and ended runs are untouched, as are the current instance's runs; a second call is a
    no-op.
    Callers must hold the daemon single-instance lock, so that the other instance is
    known to be gone.
    """
    with run_log.transaction() as tx:
        tx.conn.execute(
            "UPDATE runs SET daemon_instance = ? WHERE status = ? AND daemon_instance != ?",
            (run_log.daemon_instance, RunStatus.PAUSED.value, run_log.daemon_instance),
        )
        rows = tx.conn.execute(
            "SELECT id, status FROM runs WHERE status = ? AND daemon_instance != ? ORDER BY id",
            (RunStatus.RUNNING.value, run_log.daemon_instance),
        ).fetchall()
        if not rows:
            return []
        now = tx.now()
        recovered = []
        for run_id, previous in rows:
            attempt_ids = [
                attempt_id
                for (attempt_id,) in tx.conn.execute(
                    "SELECT id FROM attempts WHERE run_id = ? AND status = ? ORDER BY id",
                    (run_id, AttemptStatus.RUNNING.value),
                )
            ]
            tx.conn.execute(
                "UPDATE attempts SET status = ?, ended_at = ? WHERE run_id = ? AND status = ?",
                (AttemptStatus.INTERRUPTED.value, now, run_id, AttemptStatus.RUNNING.value),
            )
            tx.conn.execute(
                "UPDATE runs SET status = ?, reason = ?, ended_at = ? WHERE id = ?",
                (RunStatus.INTERRUPTED.value, INTERRUPTED_REASON, now, run_id),
            )
            tx.append_event(
                run_id,
                EventKind.RUN_INTERRUPTED,
                {
                    "from": previous,
                    "reason": INTERRUPTED_REASON,
                    "attempt_ids": attempt_ids,
                },
            )
            recovered.append(fetch_run(tx.conn, run_id))
    return recovered

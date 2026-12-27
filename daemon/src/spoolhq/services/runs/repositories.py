"""The git repositories that were in a run's worktree before its first agent started (T133)."""

import json
from collections.abc import Mapping

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import Attempt


def record_repositories(run_log: RunLog, attempt: Attempt, found: Mapping[str, str]) -> None:
    """Store them on the attempt: each ``.git``'s path and fingerprint."""
    with run_log.transaction() as tx:
        tx.conn.execute(
            "UPDATE attempts SET repositories = ? WHERE id = ?", (json.dumps(found), attempt.id)
        )


def recorded_repositories(run_log: RunLog, run_id: int) -> dict[str, str] | None:
    """The run's first list; None when no attempt stored one."""
    with run_log._reading() as conn:
        row = conn.execute(
            "SELECT repositories FROM attempts WHERE run_id = ? AND repositories IS NOT NULL "
            "ORDER BY number LIMIT 1",
            (run_id,),
        ).fetchone()
    return None if row is None else dict(json.loads(row[0]))

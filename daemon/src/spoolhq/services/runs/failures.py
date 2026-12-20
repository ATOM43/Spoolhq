"""What an attempt failed on, the repair SpoolHQ made to it (T71) and its dependency record
(T97), kept on its row."""

import json
from collections.abc import Mapping
from typing import Any

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import Attempt, EventKind


def record_failure(run_log: RunLog, attempt: Attempt, failure: Mapping[str, Any]) -> None:
    """Store the attempt's failure class (``services/runloop/failures.py``)."""
    with run_log.transaction() as tx:
        tx.conn.execute(
            "UPDATE attempts SET failure = ? WHERE id = ?", (json.dumps(failure), attempt.id)
        )


def record_repair(run_log: RunLog, attempt: Attempt, repair: Mapping[str, Any]) -> None:
    """Store the repair on the attempt and append it to the attempt's events as
    ``attempt.repair``, so the transcript shows it: a repair is never silent."""
    with run_log.transaction() as tx:
        tx.conn.execute(
            "UPDATE attempts SET repair = ? WHERE id = ?", (json.dumps(repair), attempt.id)
        )
        tx.append_event(attempt.run_id, EventKind.ATTEMPT_REPAIR, dict(repair), attempt.id)


def record_commands(run_log: RunLog, attempt: Attempt, commands: Mapping[str, Any]) -> None:
    """Store the agent's failed and genuinely denied commands (T98) on the attempt."""
    with run_log.transaction() as tx:
        tx.conn.execute(
            "UPDATE attempts SET commands = ? WHERE id = ?", (json.dumps(commands), attempt.id)
        )


def record_lock(run_log: RunLog, attempt: Attempt, lock: Mapping[str, Any]) -> None:
    """Store the attempt's dependency record (``services/runloop/locking.py``) and append it
    as ``attempt.lock``, so the transcript shows every approval and lock."""
    with run_log.transaction() as tx:
        tx.conn.execute("UPDATE attempts SET lock = ? WHERE id = ?", (json.dumps(lock), attempt.id))
        tx.append_event(attempt.run_id, EventKind.ATTEMPT_LOCK, dict(lock), attempt.id)

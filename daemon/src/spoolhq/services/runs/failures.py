"""What an attempt failed on, the repair SpoolHQ made to it (T71) and its dependency record
(T97), kept on its row."""

import json
from collections.abc import Mapping
from typing import Any

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import Attempt, EventKind
from spoolhq.services.runs.rows import Transaction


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
    """Store the agent's failed and genuinely denied commands (T98) on the attempt, after the
    warnings it already has."""
    with run_log.transaction() as tx:
        if warnings := [*_warnings(tx, attempt), *commands.get("warnings", ())]:
            commands = {**commands, "warnings": list(dict.fromkeys(warnings))}
        tx.conn.execute(
            "UPDATE attempts SET commands = ? WHERE id = ?", (json.dumps(commands), attempt.id)
        )


def _warnings(tx: Transaction, attempt: Attempt) -> list[str]:
    [text] = tx.conn.execute("SELECT commands FROM attempts WHERE id = ?", (attempt.id,)).fetchone()
    return list(json.loads(text or "{}").get("warnings", ()))


def record_warning(run_log: RunLog, attempt: Attempt, text: str) -> None:
    """Add a warning to the attempt, once, which the Run tab and ``spool runs`` show (T133)."""
    with run_log.transaction() as tx:
        warnings = json.dumps(list(dict.fromkeys([*_warnings(tx, attempt), text])))
        empty = json.dumps({"failed": [], "interrupted": [], "denied": []})
        tx.conn.execute(
            "UPDATE attempts SET commands = json_set(coalesce(commands, ?), '$.warnings', json(?)) "
            "WHERE id = ?",
            (empty, warnings, attempt.id),
        )


def record_lock(run_log: RunLog, attempt: Attempt, lock: Mapping[str, Any]) -> None:
    """Store the attempt's dependency record (``services/runloop/locking.py``) and append it
    as ``attempt.lock``, so the transcript shows every approval and lock."""
    with run_log.transaction() as tx:
        tx.conn.execute("UPDATE attempts SET lock = ? WHERE id = ?", (json.dumps(lock), attempt.id))
        tx.append_event(attempt.run_id, EventKind.ATTEMPT_LOCK, dict(lock), attempt.id)

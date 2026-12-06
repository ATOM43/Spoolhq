"""What an attempt failed on and the repair SpoolHQ made to it (T71), kept on its row."""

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

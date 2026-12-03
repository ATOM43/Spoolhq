"""The merge policy's decision for a run (T18): an event, and the run row's ``policy``.
Also the unattended session a run carries (T76), the row's ``unattended``."""

import json
from collections.abc import Mapping
from typing import Any

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import EventKind, Run
from spoolhq.services.runs.rows import encode_payload, fetch_run


def record_policy(run_log: RunLog, run_id: int, decision: Mapping[str, Any]) -> Run:
    """Append a ``policy.decision`` event with ``decision`` (``mode`` and ``rules``) and
    store it on the run, in one transaction."""
    with run_log.transaction() as tx:
        tx.append_event(run_id, EventKind.POLICY_DECISION, decision)
        tx.conn.execute(
            "UPDATE runs SET policy = ? WHERE id = ?", (encode_payload(dict(decision)), run_id)
        )
        return fetch_run(tx.conn, run_id)


def save_session(run_log: RunLog, run_id: int, session: Mapping[str, Any]) -> None:
    """Store an unattended session on the run it is working on."""
    with run_log.transaction() as tx:
        tx.conn.execute(
            "UPDATE runs SET unattended = ? WHERE id = ?", (encode_payload(dict(session)), run_id)
        )


def load_session(run_log: RunLog, run_id: int) -> dict[str, Any] | None:
    """The unattended session stored on ``run_id``, or None."""
    with run_log.transaction() as tx:
        row = tx.conn.execute("SELECT unattended FROM runs WHERE id = ?", (run_id,)).fetchone()
    return json.loads(row[0]) if row is not None and row[0] is not None else None

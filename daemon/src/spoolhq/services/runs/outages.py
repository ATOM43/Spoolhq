"""How long a run has been waiting for the network (T158), kept as events on the run, so the
count survives a restart. The latest ``outage`` value counts; null once a try got through."""

import json
from dataclasses import asdict, dataclass

from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import EventKind

OUTAGE = "outage"
"""Event key: the outage as below, null when it ended."""


@dataclass(frozen=True)
class Outage:
    since: str
    """When the first try failed (ISO 8601)."""
    tries: int
    host: str
    source: str
    """What failed: ``runloop.outage.Source``."""


def run_outage(run_log: RunLog, run_id: int) -> Outage | None:
    """The outage the run is in, or None."""
    with run_log._reading() as conn:
        row = conn.execute(
            "SELECT payload FROM events WHERE run_id = ? AND kind = ? "
            "AND json_type(payload, '$.' || ?) IS NOT NULL ORDER BY id DESC LIMIT 1",
            (run_id, EventKind.LOG.value, OUTAGE),
        ).fetchone()
    said = None if row is None else json.loads(row[0])[OUTAGE]
    return None if said is None else Outage(**said)


def record_outage(run_log: RunLog, run_id: int, message: str, outage: Outage | None) -> None:
    said = None if outage is None else asdict(outage)
    run_log.append_event(run_id, EventKind.LOG, {"message": message, OUTAGE: said})

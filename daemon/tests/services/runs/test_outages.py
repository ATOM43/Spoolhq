"""The outage a run is in, kept as events (T158)."""

from pathlib import Path

from spoolhq.services.runs import Outage, RunLog, record_outage, run_outage


def test_the_latest_word_counts(workspace: Path) -> None:
    outage = Outage("2026-10-18T09:00:00+00:00", 2, "github.com", "github")
    with RunLog(workspace, daemon_instance="A") as log:
        run, other = log.start_run("T01"), log.start_run("T02")
        assert run_outage(log, run.id) is None
        record_outage(log, run.id, "no connection", outage)
    with RunLog(workspace, daemon_instance="B") as log:
        assert (run_outage(log, run.id), run_outage(log, other.id)) == (outage, None)
        record_outage(log, run.id, "it is back", None)
        assert run_outage(log, run.id) is None

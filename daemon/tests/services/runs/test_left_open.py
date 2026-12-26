"""Attempts that an internal error left ``running`` before T131."""

from pathlib import Path

import pytest

from spoolhq.services.runs import AttemptKind, AttemptStatus, RunLog, RunStatus


@pytest.mark.parametrize("ended", ["blocked", "cancelled", "done", "interrupted"])
def test_an_open_attempt_of_an_ended_run_reads_as_interrupted(tmp_path: Path, ended: str) -> None:
    with RunLog(tmp_path, daemon_instance="test") as log:
        run = log.start_run("T01")
        attempt = log.start_attempt(run.id, AttemptKind.INITIAL)
        assert log.get_attempt(attempt.id).status is AttemptStatus.RUNNING
        closed = log.set_run_status(run.id, RunStatus(ended), "x")
        [found] = log.list_attempts(run.id)
        assert found == log.get_attempt(attempt.id)
        assert (found.status, found.ended_at) == (AttemptStatus.INTERRUPTED, closed.ended_at)


def test_a_later_attempt_closes_it_too_and_a_paused_run_changes_nothing(tmp_path: Path) -> None:
    with RunLog(tmp_path, daemon_instance="test") as log:
        run = log.start_run("T01")
        log.start_attempt(run.id, AttemptKind.INITIAL)
        log.set_run_status(run.id, RunStatus.BLOCKED, "x")
        log.reopen_run(run.id)
        second = log.start_attempt(run.id, AttemptKind.PR_CHANGES)
        states = [a.status.value for a in log.list_attempts(run.id)]
        assert states == ["interrupted", "running"]
        log.set_run_status(run.id, RunStatus.PAUSED, "x")
        assert log.get_attempt(second.id).status is AttemptStatus.RUNNING
        assert log.finish_attempt(second.id, AttemptStatus.APPROVED).ended_at is not None

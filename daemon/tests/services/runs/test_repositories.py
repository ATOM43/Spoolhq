"""The stored list of repositories, and warnings that later records keep (T133)."""

from pathlib import Path

from spoolhq.services.runs import (
    AttemptKind,
    RunLog,
    record_commands,
    record_repositories,
    record_warning,
    recorded_repositories,
)


def test_the_runs_first_list_counts_and_survives_a_restart(workspace: Path) -> None:
    with RunLog(workspace, daemon_instance="A") as log:
        run = log.start_run("T01")
        first = log.start_attempt(run.id, AttemptKind.INITIAL)
        assert recorded_repositories(log, run.id) is None
        found = {"node_modules/p/.git": "ab", "odd\udcff/.git": "cd"}  # a name that isn't UTF-8
        record_repositories(log, first, found)
    with RunLog(workspace, daemon_instance="B") as log:
        assert recorded_repositories(log, run.id) == found


def test_a_warning_is_kept_once_with_the_commands(workspace: Path) -> None:
    with RunLog(workspace, daemon_instance="A") as log:
        run = log.start_run("T01")
        attempt = log.start_attempt(run.id, AttemptKind.INITIAL)
        record_warning(log, attempt, "one")
        record_warning(log, attempt, "one")
        record_commands(log, attempt, {"failed": [], "denied": ["x"], "warnings": ["two"]})
        record_warning(log, attempt, "three")
        [stored] = log.list_attempts(run.id)
        assert stored.commands == {
            "failed": [],
            "denied": ["x"],
            "warnings": ["one", "two", "three"],
        }

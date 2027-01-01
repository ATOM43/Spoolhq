"""The stack commands that failed when they were last checked (T170)."""

import json
from pathlib import Path

import pytest

from spoolhq.services.projects import Commands
from spoolhq.services.projects.commands_check import (
    CHECK_FILE,
    FailedCheck,
    failed_checks,
    record_checks,
)

NOW = Commands(lint="just lint", test="just test")


def failure(gate: str = "test", command: str = "just test", output: str = "no") -> FailedCheck:
    data = {"gate": gate, "command": command, "status": "failed", "commit": "c", "time": "t"}
    return FailedCheck.model_validate({**data, "output": output})


def test_an_entry_counts_while_its_command_is_the_same(tmp_path: Path) -> None:
    assert failed_checks(tmp_path, NOW) == []
    record_checks(tmp_path, failed=[failure()], current=NOW)
    assert failed_checks(tmp_path, NOW) == [failure()]
    assert failed_checks(tmp_path, Commands(test="just check")) == []
    assert failed_checks(tmp_path, Commands()) == []


def test_a_later_result_replaces_the_entry_and_a_pass_removes_it(tmp_path: Path) -> None:
    record_checks(tmp_path, failed=[failure(), failure("lint", "just lint")], current=NOW)
    record_checks(tmp_path, failed=[failure(output="again")], current=NOW)
    assert [e.output for e in failed_checks(tmp_path, NOW)] == ["no", "again"]
    record_checks(tmp_path, passed=[("test", "just test"), ("lint", "ruff check")])
    assert [e.gate for e in failed_checks(tmp_path, NOW)] == ["lint"]
    record_checks(tmp_path, passed=[("lint", "just lint")])
    assert not (tmp_path / CHECK_FILE).exists()


def test_a_text_that_is_not_saved_keeps_the_saved_ones_entry(tmp_path: Path) -> None:
    record_checks(tmp_path, failed=[failure()], current=NOW)
    record_checks(tmp_path, failed=[failure(command="just check")], current=NOW)
    assert failed_checks(tmp_path, NOW) == [failure()]
    new = Commands(test="just check")
    assert [e.command for e in failed_checks(tmp_path, new)] == ["just check"]
    record_checks(tmp_path, passed=[("lint", "x")], current=new)
    assert len(json.loads((tmp_path / CHECK_FILE).read_text(encoding="utf-8"))) == 1


@pytest.mark.parametrize("damaged", ["", "{}", '[{"gate": "deploy"}]', "\x00"])
def test_a_damaged_file_says_nothing_and_is_replaced(tmp_path: Path, damaged: str) -> None:
    (tmp_path / CHECK_FILE).parent.mkdir()
    (tmp_path / CHECK_FILE).write_text(damaged, encoding="utf-8")
    assert failed_checks(tmp_path, NOW) == []
    record_checks(tmp_path, failed=[failure()], current=NOW)
    assert failed_checks(tmp_path, NOW) == [failure()]

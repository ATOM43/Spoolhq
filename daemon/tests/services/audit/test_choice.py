"""What the user decided: kept with an ETag, checked, and never forgotten."""

from pathlib import Path

import pytest

from spoolhq.services.audit import (
    Choice,
    ChoiceError,
    Report,
    Target,
    choice_data,
    read_choice,
    save_choice,
    save_report,
    take_all,
)
from spoolhq.services.audit.choice import CHOICE_FILE
from spoolhq.services.audit.model import finding
from spoolhq.services.projects import EditConflict, etag_of
from tests.services.audit.conftest import TOKEN
from tests.services.audit.test_reports import report

LINT = finding("lint", "a.py", "lint", "t")
PROPOSED = Target(keep=False, summary="Proposed.", rules=["a never imports b"])


def saved(run_data: Path, choice: Choice) -> Choice:
    save_choice(run_data, choice, etag_of(choice_data(run_data)))
    return read_choice(run_data)


@pytest.fixture
def last(tmp_path: Path) -> Report:
    return save_report(tmp_path, report(LINT).model_copy(update={"target": PROPOSED}))


def test_left_out_stays_when_the_finding_is_gone(tmp_path: Path, last: Report) -> None:
    assert saved(tmp_path, Choice(leave_out=[LINT.id, LINT.id])).leave_out == [LINT.id]
    save_report(tmp_path, report())
    assert saved(tmp_path, Choice(leave_out=[LINT.id])).leave_out == [LINT.id]
    assert saved(tmp_path, Choice()).leave_out == []
    with pytest.raises(ChoiceError, match="no finding"):
        saved(tmp_path, Choice(leave_out=[LINT.id]))


def test_confirm_change_and_open_again(tmp_path: Path, last: Report) -> None:
    assert saved(tmp_path, Choice(confirmed=True)).target == PROPOSED
    mine = PROPOSED.model_copy(update={"summary": f"Mine {TOKEN}", "rules": ["# one\nline"]})
    kept = saved(tmp_path, Choice(target=mine, confirmed=True))
    assert kept.target and kept.target.rules == ["one line"] and TOKEN not in str(kept)
    opened = saved(tmp_path, kept.model_copy(update={"confirmed": False}))
    assert not opened.confirmed and opened.target == kept.target


def test_nothing_to_confirm(tmp_path: Path) -> None:
    with pytest.raises(ChoiceError, match="none to confirm"):
        saved(tmp_path, Choice(confirmed=True))
    assert choice_data(tmp_path) == b""


def test_an_old_etag_changes_nothing(tmp_path: Path, last: Report) -> None:
    old = etag_of(choice_data(tmp_path))
    save_choice(tmp_path, Choice(confirmed=True), old)
    with pytest.raises(EditConflict):
        save_choice(tmp_path, Choice(), old)
    assert read_choice(tmp_path).confirmed


@pytest.mark.parametrize("data", [b"{", b"\xff", b'{"leave_out": ["../x"]}', b'{"other": 1}'])
def test_a_damaged_file_is_never_taken_as_empty(tmp_path: Path, last: Report, data: bytes) -> None:
    (tmp_path / CHOICE_FILE).write_bytes(data)
    with pytest.raises(ChoiceError, match="Repair or delete"):
        saved(tmp_path, Choice())
    assert (tmp_path / CHOICE_FILE).read_bytes() == data


def test_a_run_that_nobody_attends_takes_all(last: Report) -> None:
    assert take_all(Choice(), last) == Choice(target=PROPOSED, confirmed=True)
    mine = Choice(leave_out=[LINT.id], target=Target(keep=True, summary="Mine."), confirmed=True)
    assert take_all(mine, last) == mine
    assert not take_all(Choice(), report()).confirmed

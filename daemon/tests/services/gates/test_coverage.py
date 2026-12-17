"""Reading a coverage total from Cobertura XML or a JSON summary, the rule (T73), and the
total kept for main before it."""

from pathlib import Path

import pytest

from spoolhq.services.gates import Coverage, read_total, stored_total


@pytest.mark.parametrize(
    ("text", "total"),
    [
        ('<?xml version="1.0" ?>\n<coverage version="7" line-rate="0.912" branch-rate="0">', 91.2),
        ('{"totals": {"percent_covered": 88.4321}}', 88.43),
        ('{"total": {"lines": {"pct": 75}}}', 75.0),
        ('{"totals": {"percent_covered": "high"}}', None),
        ('{"totals": {"percent_covered": 120}}', None),
        ("<report/>", None),
        ("{broken", None),
    ],
)
def test_read_total(tmp_path: Path, text: str, total: float | None) -> None:
    (tmp_path / "coverage.xml").write_text(text, encoding="utf-8")
    assert read_total(tmp_path, "coverage.xml") == total


def test_a_missing_report_or_one_outside_the_worktree_has_no_total(tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "out.json").write_text('{"total": {"lines": {"pct": 99}}}', encoding="utf-8")
    assert read_total(worktree, "coverage.xml") is None
    assert read_total(worktree, "../out.json") is None


def test_the_total_from_before_the_mark_is_still_read(tmp_path: Path) -> None:
    assert stored_total(tmp_path) is None
    (tmp_path / "coverage.json").write_text('{"total": 91.2, "ticket": "T07"}', encoding="utf-8")
    assert stored_total(tmp_path) == 91.2
    (tmp_path / "coverage.json").write_text("nonsense", encoding="utf-8")
    assert stored_total(tmp_path) is None


def test_the_t10_case_99_4_to_98_8_passes() -> None:
    """Dogfood: T10 was blocked by "Coverage fell from 99.4% to 98.8%"."""
    check = Coverage(98.8, 99.4, 1.0, 85, merges=3)
    assert check.state == "passed"
    assert check.text == (
        "Coverage passed, 0.4 points to spare: "
        "measured 98.8%, high-water mark 99.4% (best of the last 3 merges), "
        "tolerance 1.0 points, floor 85%"
    )


def test_more_than_the_tolerance_below_the_mark_fails_and_names_every_number() -> None:
    check = Coverage(98.3, 99.4, 1.0, 85, merges=5)
    assert check.state == "failed"
    assert check.text == (
        "Coverage is more than the tolerance below the high-water mark: "
        "measured 98.3%, high-water mark 99.4% (best of the last 5 merges), "
        "tolerance 1.0 points, floor 85%; "
        "the lowest that passes is 98.4%"
    )


def test_below_the_floor_fails_on_the_floor_not_the_tolerance() -> None:
    floor = Coverage(84.9, 86.0, 1.0, 85)
    assert floor.state == "failed"
    assert floor.text == (
        "Coverage is below the floor: "
        "measured 84.9%, high-water mark 86% (the last merge), tolerance 1.0 points, floor 85%; "
        "the lowest that passes is 85%"
    )


def test_a_tolerance_of_zero_fails_any_drop() -> None:
    assert Coverage(99.3, 99.4, 0, 85).state == "failed"
    assert Coverage(99.4, 99.4, 0, 85).state == "passed"


@pytest.mark.parametrize(
    ("total", "mark", "floor", "state"),
    [
        (99.6, 99.4, 85, "passed"),
        (98.4, 99.4, 85, "passed"),  # exactly the tolerance: not more than it
        (98.39, 99.4, 85, "failed"),
        (85.1, None, 85, "passed"),
        (84.9, None, 85, "failed"),  # the floor holds before there is a mark
        (3.0, None, 0, "passed"),
        (None, 99.4, 85, "not_checked"),
    ],
)
def test_the_rule_at_its_edges(
    total: float | None, mark: float | None, floor: float, state: str
) -> None:
    assert Coverage(total, mark, 1.0, floor).state == state


def test_no_tolerance_goes_below_the_floor() -> None:
    assert Coverage(84.9, 99.4, 100, 85).state == "failed"

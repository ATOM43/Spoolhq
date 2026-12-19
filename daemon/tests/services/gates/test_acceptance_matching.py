"""How an expected ``json`` value matches a response (decision 664), and what a mismatch says."""

from typing import Any

import pytest

from spoolhq.services.gates.acceptance import OUTPUT_CHARS, subset_mismatch
from spoolhq.services.gates.cases import parse_case_file
from tests.conftest import FIXTURES_DIR

DOGFOOD = FIXTURES_DIR / "dogfood_cases"
"""The case files committed in the dogfood project (sim-dashboard-detailed-local), copied
as they were on its main: T05, T06, T07, T10 and T11, nine cases in all."""


def row(n: int, status: str = "Open") -> dict[str, Any]:
    return {"id": n, "component_id": None, "description": f"d{n}", "status": status}


OPEN3 = [{"status": "Open"}] * 3


def test_an_object_names_only_the_fields_it_is_about() -> None:
    assert subset_mismatch({"status": "Open"}, row(1)) is None
    assert subset_mismatch({"status": "Open", "id": 1}, row(1)) is None


def test_a_key_the_response_lacks_fails_and_is_named() -> None:
    assert subset_mismatch({"owner": "ann"}, row(1)) == '$.owner: missing, expected "ann"'
    assert subset_mismatch({"status": "Open"}, {"state": "Open"}) is not None


def test_a_list_matches_rows_of_the_same_length_item_by_item() -> None:
    assert subset_mismatch(OPEN3, [row(1), row(2), row(3)]) is None


def test_a_shorter_list_fails_and_names_both_lengths() -> None:
    found = subset_mismatch(OPEN3, [row(1), row(2)])
    assert found is not None
    assert found.startswith("$: expected 3 items, got 2: [{")


def test_a_longer_list_fails() -> None:
    found = subset_mismatch(OPEN3, [row(n) for n in range(1, 5)])
    assert found is not None
    assert found.startswith("$: expected 3 items, got 4")
    assert subset_mismatch([], [row(1)]) is not None
    assert subset_mismatch([], []) is None


def test_order_is_positional() -> None:
    expected = [{"id": 1}, {"id": 2}, {"id": 3}]
    assert subset_mismatch(expected, [row(1), row(2), row(3)]) is None
    assert subset_mismatch(expected, [row(2), row(1), row(3)]) == "$[0].id: expected 1, got 2"


def test_a_nested_object_in_an_item_matches_by_the_same_rule() -> None:
    actual = [{"id": 1, "latest": {"revision": "rev3", "verdict": "PASS", "mm": 0.4}}]
    assert subset_mismatch([{"latest": {"verdict": "PASS"}}], actual) is None
    assert subset_mismatch([{"latest": {"verdict": "FAIL"}}], actual) == (
        '$[0].latest.verdict: expected "FAIL", got "PASS"'
    )


def test_a_nested_list_in_an_item_must_match_in_length() -> None:
    actual = [{"id": 1, "history": ["rev1", "rev2", "rev3"]}]
    assert subset_mismatch([{"history": ["rev1", "rev2", "rev3"]}], actual) is None
    found = subset_mismatch([{"history": ["rev1", "rev2"]}], actual)
    assert found is not None
    assert found.startswith("$[0].history: expected 2 items, got 3")


@pytest.mark.parametrize(
    ("expected", "actual"), [(1, "1"), ("1", 1), (1, 1.0), (1.0, 1), (1, True), (False, 0)]
)
def test_a_scalar_must_have_the_same_type(expected: Any, actual: Any) -> None:
    assert subset_mismatch(expected, expected) is None
    assert subset_mismatch(expected, actual) is not None
    assert subset_mismatch({"n": expected}, {"n": actual}) is not None


def test_an_expected_null_needs_a_present_null() -> None:
    assert subset_mismatch({"latest": None}, {"latest": None}) is None
    assert subset_mismatch({"latest": None}, {}) == "$.latest: missing, expected null"
    assert subset_mismatch({"latest": None}, {"latest": 0}) == "$.latest: expected null, got 0"


def test_an_expectation_naming_every_field_still_passes() -> None:
    full = [row(1), row(2, "Resolved")]
    assert subset_mismatch(full, [dict(r) for r in full]) is None
    assert subset_mismatch(row(1), row(1)) is None


def _expectations() -> list[tuple[str, Any]]:
    found = []
    for path in sorted(DOGFOOD.glob("*.yaml")):
        parsed = parse_case_file(path.read_text(encoding="utf-8"), path.stem)
        found += [(case.name, case.http.json_subset) for case in parsed.cases if case.http]
    return found


def _with_extras(value: Any) -> Any:
    """``value`` as a real response would carry it: every object with an id and more."""
    if isinstance(value, dict):
        return {"id": 7, "created": "2026-12-19", **{k: _with_extras(v) for k, v in value.items()}}
    if isinstance(value, list):
        return [_with_extras(item) for item in value]
    return value


def test_the_dogfood_projects_committed_cases_still_match() -> None:
    expectations = _expectations()
    assert len(expectations) == 9
    for name, expected in expectations:
        if expected is None:
            continue  # status only: the matcher never sees it
        assert subset_mismatch(expected, expected) is None, name
        assert subset_mismatch(expected, _with_extras(expected)) is None, name


def test_a_mismatch_names_the_path_and_both_values() -> None:
    actual = [row(1), row(2, "Resolved"), row(3)]
    assert subset_mismatch(OPEN3, actual) == '$[1].status: expected "Open", got "Resolved"'


def test_a_long_value_is_cut_at_the_bound_and_marked() -> None:
    rows = [row(n) for n in range(1, 40)]
    found = subset_mismatch(OPEN3, rows)
    assert found is not None
    quoted = found.split(": ", 2)[2]
    assert quoted.endswith("characters)")
    assert "… (truncated, " in quoted
    assert len(quoted.split("…")[0]) == OUTPUT_CHARS
    short = subset_mismatch(OPEN3, rows[:4])
    assert short is not None
    assert "truncated" not in short

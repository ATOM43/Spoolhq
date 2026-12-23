"""An item is gate-checked only when its cases prove every one of its assertions (T100)."""

from pathlib import Path

import pytest

from spoolhq.services.gates import (
    CaseError,
    GateName,
    GateResult,
    GateRun,
    GateStatus,
    case_path,
    dump_cases,
    gate_checked,
    load_cases,
    parse_case_file,
)

A, B, C = "it exports a header", "it drops archived orders", "it sorts by date"


def _run(acceptance: GateStatus = GateStatus.PASSED) -> GateRun:
    name: GateName = "acceptance"
    return GateRun((GateResult(name, name, acceptance, None, 0.0, "", (), 0, False, None),))


def _file(assertions: list[str], *asserts: list[int]) -> str:
    """Item 1 with ``assertions`` and one case per ``asserts``, named c1, c2, …"""
    cases = "".join(
        f"- {{name: c{n}, item: 1, asserts: {found}, command: {{argv: [a], stdout: x}}}}\n"
        for n, found in enumerate(asserts, 1)
    )
    return f"ticket: T03\nitems:\n- {{item: 1, assertions: {assertions}}}\ncases:\n{cases}"


def _claims(assertions: list[str], *asserts: list[int]) -> list[tuple[str, tuple[str, ...]]] | None:
    """What is left to the reviewer: each assertion with the cases that proved it, or
    ``None`` when the item is fully gate-checked."""
    found = parse_case_file(_file(assertions, *asserts), "T03")
    check = gate_checked([("x", None)], {}, _run(), (), found.cases, found.items)[1]
    assert check.passed and check.cases == tuple(case.name for case in found.cases)
    return [(a.text, a.cases) for a in check.assertions] if check.partial else None


def test_two_assertions_and_one_case_for_both_is_gate_checked() -> None:
    assert _claims([A, B], [1, 2]) is None


def test_two_assertions_and_one_case_for_one_is_the_reviewers() -> None:
    assert _claims([A, B], [1]) == [(A, ("c1",)), (B, ())]


def test_two_assertions_and_two_cases_for_one_each_is_gate_checked() -> None:
    assert _claims([A, B], [1], [2]) is None


def test_three_assertions_and_cases_for_1_and_3_leaves_2() -> None:
    assert _claims([A, B, C], [1], [3]) == [(A, ("c1",)), (B, ()), (C, ("c2",))]


def test_one_assertion_and_one_case_for_it_is_gate_checked() -> None:
    assert _claims([A], [1]) is None


def test_a_declined_item_is_unaffected_by_assertions() -> None:
    found = parse_case_file(_file([A], [1]), "T03")
    assert gate_checked([("x", None)], {}, _run(), {1}, found.cases, found.items) == {}


@pytest.mark.parametrize("status", [GateStatus.FAILED, GateStatus.NOT_CHECKED])
def test_full_cover_is_never_a_pass_when_the_gate_did_not_pass(status: GateStatus) -> None:
    found = parse_case_file(_file([A], [1]), "T03")
    assert gate_checked([("x", None)], {}, _run(status), (), found.cases, found.items) == {}
    marked = gate_checked([("x", "gate:acceptance")], {}, _run(status), (), found.cases)
    assert not marked[1].passed


def test_an_item_marked_for_acceptance_that_no_case_checks_is_the_reviewers() -> None:
    found = parse_case_file(_file([A], [1]), "T03")
    items = [("x", None), ("y", "gate:acceptance")]
    assert list(gate_checked(items, {}, _run(), (), found.cases, found.items)) == [1]


@pytest.mark.parametrize(
    ("asserts", "why"),
    [
        ([3], "case 'c1': 'asserts' 3 is out of range: item 1 has 2 assertions"),
        ([0], "case 'c1': 'asserts' 0 is out of range"),
        ([1, 1], "case 'c1': 'asserts' names an assertion twice"),
        ([], "case 'c1': 'asserts' is empty"),
    ],
    ids=["past-the-end", "zero", "duplicate", "empty"],
)
def test_a_wrong_asserts_is_refused_naming_the_case(asserts: list[int], why: str) -> None:
    with pytest.raises(CaseError, match=why):
        parse_case_file(_file([A, B], asserts), "T03")


def test_asserts_and_assertions_come_together() -> None:
    text = _file([A], [1])
    with pytest.raises(CaseError, match="case 'c1': item 1 has assertions, so 'asserts' must"):
        parse_case_file(text.replace("asserts: [1], ", ""), "T03")
    with pytest.raises(CaseError, match="case 'c1': 'asserts' 1 is out of range: item 1 has 0"):
        parse_case_file(text.replace("- {item: 1,", "- {item: 2,"), "T03")
    with pytest.raises(CaseError, match="items lists an item twice"):
        parse_case_file(text.replace("cases:\n", "- {item: 1, assertions: [z]}\ncases:\n"), "T03")


def test_a_file_with_assertions_round_trips_byte_for_byte() -> None:
    long = "smoke.js no longer references 'items': " + "a long assertion that gets folded " * 5
    found = parse_case_file(_file([A, long.strip()], [1], [2]), "T03")
    written = dump_cases("T03", tuple(found.cases), tuple(found.declined), tuple(found.items))
    again = parse_case_file(written, "T03")
    assert again == found
    assert (
        dump_cases("T03", tuple(again.cases), tuple(again.declined), tuple(again.items)) == written
    )


OLD = "ticket: T03\ncases:\n- {name: c1, item: 1, command: {argv: [a], stdout: x}}\n"


def test_an_old_file_is_partly_covered_and_left_as_it_is_on_disk(tmp_path: Path) -> None:
    file = tmp_path / case_path("tests/acceptance", "T03")
    file.parent.mkdir(parents=True)
    file.write_bytes(OLD.encode())

    found = load_cases(tmp_path, "tests/acceptance", "T03")
    assert found is not None
    check = gate_checked([("x", None)], {}, _run(), (), found.cases, found.items)[1]

    assert check.partial and check.assertions == ()
    assert check.describe().startswith('acceptance passed, case "c1"; the case file doesn\'t say')
    assert file.read_bytes() == OLD.encode()

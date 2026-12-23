"""An item is gate-checked only when its cases and gates prove every one of its assertions
(T100 and its follow-up)."""

import re
from pathlib import Path
from typing import cast

import pytest

from spoolhq.services.gates import (
    CaseError,
    GateCheck,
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


# --- what the other gates prove (T100 follow-up) ----------------------------------------

COMMANDS: dict[str, str | None] = {"test": "just test", "lint": "just lint"}
SUITE, HEADER = "the suite passes", "the export has a header row"
BOTH = "`just test` passes and the export has a header row"


def _gates(**statuses: GateStatus) -> GateRun:
    """``acceptance`` and ``test`` passed unless said otherwise, and any other gate named."""
    found = {"acceptance": GateStatus.PASSED, "test": GateStatus.PASSED, **statuses}
    return GateRun(
        tuple(
            GateResult(cast("GateName", name), name, status, None, 0.0, "", (), 0, False, None)
            for name, status in found.items()
        )
    )


def _item(gate_asserts: str = "", cases: str = "[]") -> str:
    declared = f", gate_asserts: {gate_asserts}" if gate_asserts else ""
    return (
        f"ticket: T03\nitems:\n- {{item: 1, assertions: [{SUITE}, {HEADER}]{declared}}}\n"
        f"cases: {cases}\n"
    )


def _case(asserts: list[int]) -> str:
    return f"[{{name: c1, item: 1, asserts: {asserts}, command: {{argv: [a], stdout: x}}}}]"


def _check(
    text: str, file: str | None, marker: str | None = None, run: GateRun | None = None
) -> GateCheck | None:
    found = parse_case_file(file, "T03") if file else None
    cases, items = (found.cases, found.items) if found else ((), ())
    return gate_checked([(text, marker)], COMMANDS, run or _gates(), (), cases, items).get(1)


def _left(check: GateCheck | None) -> list[tuple[str, tuple[str, ...], tuple[str, ...]]]:
    assert check is not None and check.partial
    return [(a.text, a.cases, a.gates) for a in check.assertions]


def test_a_command_beside_another_claim_leaves_that_claim_to_the_reviewer() -> None:
    check = _check(BOTH, _item("{test: [1]}"))
    assert _left(check) == [(SUITE, (), ("`just test`",)), (HEADER, (), ())]
    assert check is not None
    assert check.describe() == "`just test` passed, proving 1 of 2 assertions"


@pytest.mark.parametrize("marker", [None, "gate:test"])
@pytest.mark.parametrize("file", [None, OLD.replace("item: 1", "item: 2"), _item()])
def test_just_test_passes_alone_stays_gate_checked_whatever_the_case_file_says(
    file: str | None, marker: str | None
) -> None:
    # The most common item there is: old plans and hand-written tickets have no entry for it.
    assert _check("`just test` passes", file, marker) == GateCheck(True, "`just test`")


def test_a_single_assertion_its_gate_proves_is_gate_checked() -> None:
    file = (
        f"ticket: T03\nitems: [{{item: 1, assertions: [{SUITE}], gate_asserts: {{test: [1]}}}}]\n"
    )
    file += "cases: []\n"
    expected = GateCheck(True, "`just test`")
    assert _check("`just test` passes on a clean checkout", file) == expected


def test_a_case_and_a_gate_together_cover_an_item() -> None:
    check = _check(BOTH, _item("{test: [1]}", _case([2])))
    assert check == GateCheck(True, "acceptance", ("c1",), also=("`just test`",))
    assert check.describe() == 'acceptance passed, case "c1"; `just test` passed'


@pytest.mark.parametrize("file", [None, OLD.replace("item: 1", "item: 2"), _item()])
def test_a_marked_gate_with_no_gate_asserts_is_the_reviewers_with_its_result_named(
    file: str | None,
) -> None:
    check = _check("No secret is committed", file, "gate:lint", _gates(lint=GateStatus.PASSED))
    assert check is not None and check.partial
    assert check.describe().startswith("lint passed")
    assert not any(a.gates or a.cases for a in check.assertions)


def test_an_old_item_naming_a_command_beside_a_claim_is_the_reviewers() -> None:
    check = _check(BOTH, None)
    assert check == GateCheck(True, "`just test`", partial=True)
    assert "doesn't say how much of the item" in check.describe()


def test_just_test_printing_passed_does_not_prove_the_claim_beside_it() -> None:
    # T100's measurement: `just test` printing `passed` was claimed for whole items.
    printed = "[{name: c1, item: 1, asserts: [1], command: {argv: [just, test], stdout: passed}}]"
    check = _check(BOTH, _item("{test: [1]}", printed))
    assert _left(check) == [(SUITE, ("c1",), ("`just test`",)), (HEADER, (), ())]


@pytest.mark.parametrize(
    "status", [s for s in GateStatus if s is not GateStatus.PASSED], ids=lambda s: s.value
)
def test_only_a_passed_gate_proves_anything(status: GateStatus) -> None:
    file = _item("{lint: [1, 2]}")
    assert _check("x", file, None, _gates(lint=GateStatus.PASSED)) == GateCheck(True, "lint")
    assert _check("x", file, None, _gates(lint=status)) is None
    marked = _check("x", file, "gate:lint", _gates(lint=status))
    assert marked == GateCheck(False, "lint")
    named = _check(BOTH, _item("{test: [1, 2]}"), None, _gates(test=status))
    assert named == GateCheck(False, "`just test`")


def test_a_declined_item_naming_a_command_reaches_the_reviewer_with_its_result() -> None:
    check = gate_checked([(BOTH, None), ("x", "gate:test")], COMMANDS, _gates(), {1, 2})
    assert check == {1: GateCheck(True, "`just test`", partial=True)}
    # Declined wins over a gate's claim on an item that names no command.
    found = parse_case_file(_item("{test: [1, 2]}"), "T03")
    assert gate_checked([("x", "gate:test")], COMMANDS, _gates(), {1}, (), found.items) == {}


@pytest.mark.parametrize(
    ("declared", "why"),
    [
        ("{test: [3]}", "item 1, gate 'test': 'gate_asserts' 3 is out of range: item 1 has 2"),
        ("{test: [0]}", "item 1, gate 'test': 'gate_asserts' 0 is out of range"),
        ("{lint: [1], test: [2, 2]}", "item 1, gate 'test': 'gate_asserts' names an assertion"),
        ("{test: []}", "item 1, gate 'test': 'gate_asserts' is empty"),
        ("{acceptance: [1]}", "item 1, gate 'acceptance': the acceptance gate proves what"),
    ],
)
def test_a_wrong_gate_asserts_is_refused_naming_the_item_and_the_gate(
    declared: str, why: str
) -> None:
    with pytest.raises(CaseError, match=re.escape(why)):
        parse_case_file(_item(declared), "T03")


def test_a_file_with_gate_asserts_round_trips_byte_for_byte() -> None:
    found = parse_case_file(_item("{test: [1], lint: [2, 1]}", _case([2])), "T03")
    written = dump_cases("T03", tuple(found.cases), tuple(found.declined), tuple(found.items))
    again = parse_case_file(written, "T03")
    assert again == found and "gate_asserts" in written
    assert (
        dump_cases("T03", tuple(again.cases), tuple(again.declined), tuple(again.items)) == written
    )
    plain = parse_case_file(_item(), "T03")
    assert "gate_asserts" not in dump_cases("T03", (), (), tuple(plain.items))

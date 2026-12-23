"""A declined acceptance item is the reviewer's, never the gate's (T90)."""

import dataclasses
import threading
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import (
    Case,
    GateCheck,
    GateName,
    GateResult,
    GateRun,
    GateStatus,
    ItemAssertions,
    gate_checked,
)
from spoolhq.services.review import ReviewInputs, review
from spoolhq.services.review.reviewer import render_review_prompt
from tests.conftest import REVIEW_FIXTURES

ACC = "gate:acceptance"
COMMANDS: dict[str, str | None] = {"test": "just test"}
APPROVE = REVIEW_FIXTURES / "approve.jsonl"

# T11 from the dogfood project (sim-dashboard-detailed-local), its case file on main: one
# case for item 2, items 1, 3 and 4 declined; item 5 names a command. Marked as re-planned.
SEED = 'seed-demands on the imported Inputs prints "created 3 demands"'
OPEN = "GET /api/demands?status=Open returns 3 rows; ?status=Resolved returns 0"
REV4 = "Importing a rev4 folder adds 'rev4' to the Bracket demand's history"
STILL_OPEN = "A Bracket demand whose latest result is rev3 PASS still has status 'Open'"
TEST = "`just test` passes"
T11 = [(SEED, ACC), (OPEN, ACC), (REV4, ACC), (STILL_OPEN, ACC), (TEST, None)]
T11_DECLINED = {1, 3, 4}


def _covered(*items: int) -> tuple[tuple[Case, ...], tuple[ItemAssertions, ...]]:
    """One case per item, proving its one assertion."""
    command = {"argv": ["just", "smoke"], "stdout": "x"}
    cases = [{"name": f"c{n}", "item": n, "asserts": [1], "command": command} for n in items]
    return (
        tuple(Case.model_validate(case) for case in cases),
        tuple(ItemAssertions(item=n, assertions=["holds"]) for n in items),
    )


def _result(name: GateName, status: GateStatus) -> GateResult:
    return GateResult(name, name, status, None, 0.0, "", (), 0, False, None)


def _run(acceptance: GateStatus, test: GateStatus = GateStatus.PASSED) -> GateRun:
    return GateRun((_result("acceptance", acceptance), _result("test", test)))


def _by_name(checked: dict[int, GateCheck]) -> dict[str, str]:
    """Item text → what the gates say, or ``reviewer`` for an item they leave alone."""
    words = {True: "passed", False: "failed"}
    return {
        text: words[checked[n].passed] if n in checked else "reviewer"
        for n, (text, _) in enumerate(T11, 1)
    }


@pytest.mark.parametrize(
    ("acceptance", "cased"), [(GateStatus.PASSED, "passed"), (GateStatus.FAILED, "failed")]
)
def test_t11_per_item_outcomes_by_name(acceptance: GateStatus, cased: str) -> None:
    checked = gate_checked(T11, COMMANDS, _run(acceptance), T11_DECLINED, *_covered(2))

    assert _by_name(checked) == {
        SEED: "reviewer",
        OPEN: cased,  # the one cased item's result stands, pass or fail
        REV4: "reviewer",
        STILL_OPEN: "reviewer",
        TEST: "passed",  # a named command still wins
    }
    assert sum(checked[n].passed for n in (1, 2, 3, 4) if n in checked) == (cased == "passed")


def test_every_item_declined_leaves_the_gate_with_nothing() -> None:
    items = T11[:4]
    assert gate_checked(items, COMMANDS, _run(GateStatus.PASSED), {1, 2, 3, 4}) == {}


def test_declined_items_reach_the_prompt_without_a_gate_marking(inputs: ReviewInputs) -> None:
    checked = gate_checked(T11, COMMANDS, _run(GateStatus.PASSED), T11_DECLINED, *_covered(2))
    rendered = dataclasses.replace(
        inputs, done_when=tuple(text for text, _ in T11), gate_checked=checked
    )
    prompt = render_review_prompt(rendered, inputs.diff)

    for n, text in ((1, SEED), (3, REV4), (4, STILL_OPEN)):
        assert f"{n}. {text}\n" in prompt
    assert f'2. {OPEN} (checked by the gates: acceptance passed, case "c2")\n' in prompt
    assert prompt.count("(checked by the gates:") == 2  # items 2 and 5, nothing else


def test_a_declined_item_is_judged_by_the_reviewer_and_does_not_block(
    inputs: ReviewInputs, home: Path
) -> None:
    # T07's items: 1 declined under gate:acceptance, 2 cased, 3 names `just test`.
    items = [(text, ACC) for text in inputs.done_when]
    checked = gate_checked(items, COMMANDS, _run(GateStatus.PASSED), {1}, *_covered(2, 3))
    assert {n: c.passed for n, c in checked.items()} == {2: True, 3: True}

    result = review(
        dataclasses.replace(inputs, gate_checked=checked),
        FakeRunner([APPROVE]),
        home=home,
        cancel=threading.Event(),
    )

    first = result.items[0]
    assert (first.source, first.result) == ("reviewer", "met")  # with file evidence
    assert all(item.result != "not_checked" for item in result.items)
    assert result.verdict == "approved"

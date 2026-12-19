"""A declined acceptance item is the reviewer's, never the gate's (T90)."""

import dataclasses

from spoolhq.services.gates import GateResult, GateRun, GateStatus, gate_checked
from spoolhq.services.review import ReviewInputs
from spoolhq.services.review.reviewer import render_review_prompt

ACCEPTANCE = GateResult(
    "acceptance", "acceptance cases", GateStatus.PASSED, None, 0.0, "", (), 0, False, None
)
# T11 from the dogfood project: five items, cases for 1 and 3, items 2, 4 and 5 declined.
T11 = [(f"item {n}", "gate:acceptance") for n in range(1, 6)]
DECLINED = {2, 4, 5}


def _failed() -> GateRun:
    return GateRun((dataclasses.replace(ACCEPTANCE, status=GateStatus.FAILED),))


def test_t11_cased_items_keep_the_gate_and_declined_ones_leave_it() -> None:
    assert gate_checked(T11, {}, GateRun((ACCEPTANCE,)), DECLINED) == {1: True, 3: True}
    assert gate_checked(T11, {}, _failed(), DECLINED) == {1: False, 3: False}


def test_every_item_declined_leaves_the_gate_with_nothing() -> None:
    assert gate_checked(T11, {}, GateRun((ACCEPTANCE,)), {1, 2, 3, 4, 5}) == {}


def test_declined_items_reach_the_prompt_without_a_gate_marking(inputs: ReviewInputs) -> None:
    checked = gate_checked(T11, {}, GateRun((ACCEPTANCE,)), DECLINED)
    prompt = render_review_prompt(
        dataclasses.replace(inputs, done_when=tuple(text for text, _ in T11), gate_checked=checked),
        inputs.diff,
    )
    for n in (2, 4, 5):
        assert f"{n}. item {n}\n" in prompt
    for n in (1, 3):
        assert f"{n}. item {n} (checked by the gates: passed)\n" in prompt

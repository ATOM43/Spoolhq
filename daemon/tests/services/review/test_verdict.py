"""Parsing the reviewer's answer, checking it against the change, and the computed verdict."""

import dataclasses
import json
from typing import Any

import pytest

from spoolhq.services.gates import GateCheck
from spoolhq.services.notes import ARCHIVE, OWN
from spoolhq.services.review import (
    CheckedReview,
    Evidence,
    InvalidReview,
    ItemResult,
    ItemVerdict,
    ReviewInputs,
    ScopeFinding,
    always_in_scope,
    check_review,
    compute_verdict,
    parse_review,
    plan_problem,
)

CODE = [{"file": "slugs.py", "location": "parse_slug"}]


def block(data: Any) -> str:
    return f"Done.\n<review>{json.dumps(data)}</review>"


def said(index: int, result: str = "met", **fields: Any) -> dict[str, Any]:
    return {"index": index, "result": result, "evidence": CODE, "reason": "r", **fields}


def body(*items: dict[str, Any], scope: Any = (), **fields: Any) -> dict[str, Any]:
    return {"items": list(items), "scope_findings": list(scope), **fields}


ALL_MET = [said(1), said(2), said(3)]


def errors(text: str, n: int = 3) -> list[str]:
    with pytest.raises(InvalidReview) as exc:
        parse_review(text, n)
    return exc.value.errors


def checked(inputs: ReviewInputs, *items: dict[str, Any], **fields: Any) -> CheckedReview:
    return check_review(inputs, parse_review(block(body(*items, **fields)), len(inputs.done_when)))


def item(index: int, result: ItemResult) -> ItemVerdict:
    return ItemVerdict(index, f"item {index}", result, "r", "reviewer")


# --- parsing -------------------------------------------------------------------------


def test_valid_review_parses_in_any_order() -> None:
    parsed = parse_review(block(body(*ALL_MET[::-1])), 3)
    assert [entry.index for entry in parsed.items] == [3, 2, 1]


def test_missing_duplicate_and_out_of_range_indices() -> None:
    assert errors(block(body(said(1), said(3)))) == ["items: index 2 missing"]
    assert errors(block(body(said(1), said(2), said(2)))) == [
        "items: index 2 appears more than once",
        "items: index 3 missing",
    ]
    assert errors(block(body(*ALL_MET, said(4)))) == ["items: index 4 out of range (1–3)"]


@pytest.mark.parametrize("reason", ["", "   ", "x" * 1001])
def test_bad_reason(reason: str) -> None:
    [error] = errors(block(body(said(1, reason=reason), *ALL_MET[1:])))
    assert error.startswith("items.0.reason: ")


@pytest.mark.parametrize("key", ["score", "confidence", "summary"])
def test_unknown_keys_are_refused(key: str) -> None:
    assert errors(block(body(*ALL_MET, **{key: 9}))) == [f"{key}: Extra inputs are not permitted"]


def test_unknown_result_and_a_missing_scope_check_are_refused() -> None:
    data = body(said(1, "passed"), *ALL_MET[1:])
    del data["scope_findings"]
    found = errors(block(data))
    assert any(error.startswith("items.0.result: ") for error in found)
    assert "scope_findings: Field required" in found


def test_last_block_is_used_and_a_code_fence_is_accepted() -> None:
    fenced = f"<REVIEW>\n```json\n{json.dumps(body(*ALL_MET))}\n```\n</Review>"
    first = block(body(said(1, "not_met"), *ALL_MET[1:]))
    assert parse_review(first + fenced, 3).items[0].result == "met"


def test_no_block_and_malformed_json() -> None:
    assert errors("verdict: approved") == ["no <review> block in the final message"]
    [error] = errors("<review>{'items': }</review>")
    assert error.startswith("the <review> block is not valid JSON: ")


# --- the verdict ---------------------------------------------------------------------


def test_all_items_met_and_nothing_out_of_scope_is_approved() -> None:
    verdict, rule = compute_verdict([item(1, "met"), item(2, "met")], [])
    assert verdict == "approved"
    assert rule == "every item is met and no change is outside the ticket's scope"


def test_one_item_not_met_requests_changes() -> None:
    assert compute_verdict([item(1, "met"), item(2, "not_met")], []) == (
        "changes_requested",
        "item 2 is not met",
    )


def test_one_item_not_checked_requests_changes() -> None:
    assert compute_verdict([item(1, "met"), item(2, "not_checked")], []) == (
        "changes_requested",
        "item 2 could not be checked",
    )


def test_a_scope_finding_requests_changes_with_every_item_met() -> None:
    assert compute_verdict([item(1, "met")], [ScopeFinding("api.py", "backend")]) == (
        "changes_requested",
        "outside the ticket's scope: api.py",
    )


def test_the_rule_names_everything_that_is_wrong() -> None:
    items = [item(1, "not_met"), item(2, "not_met"), item(3, "not_checked")]
    _, rule = compute_verdict(items, [ScopeFinding("a", "x"), ScopeFinding("a", "y")])
    assert rule == (
        "items 1, 2 are not met; item 3 could not be checked; outside the ticket's scope: a"
    )


def test_no_items_requests_changes() -> None:
    """Chosen: nothing was checked, so nothing is approved (``review()`` refuses such a
    ticket before it runs an agent)."""
    assert compute_verdict([], []) == (
        "changes_requested",
        'there is no "Done when" item to check',
    )


@pytest.mark.parametrize("stated", ["approve", "changes_requested", None, {"x": 1}])
def test_a_stated_verdict_is_ignored_and_recorded(inputs: ReviewInputs, stated: Any) -> None:
    approved = checked(inputs, *ALL_MET, verdict=stated)
    assert compute_verdict(approved.items, approved.scope_findings)[0] == "approved"
    rejected = checked(inputs, said(1, "not_met"), *ALL_MET[1:], verdict=stated)
    assert compute_verdict(rejected.items, rejected.scope_findings)[0] == "changes_requested"
    for found in (approved, rejected):
        [line] = found.ignored
        assert line == f"the reviewer stated a verdict ({json.dumps(stated)}); code computes it"


# --- evidence ------------------------------------------------------------------------


def test_met_with_a_file_in_the_change_is_kept(inputs: ReviewInputs) -> None:
    found = checked(inputs, *ALL_MET)
    assert found.items[0].result == "met"
    assert found.items[0].evidence == (Evidence("slugs.py", "parse_slug"),)
    assert found.items[0].downgraded is None
    assert found.ignored == ()


@pytest.mark.parametrize("result", ["met", "not_met"])
@pytest.mark.parametrize(
    ("evidence", "why"),
    [
        ([], "it named no file"),
        ([{"file": " ", "location": "1"}], "it named no file"),
        ([{"file": "other.py", "location": "1"}], "other.py is not in the change"),
        ([{"file": "slugs.py"}], "it gave no line range or symbol in slugs.py"),
        ([{"file": "the agent's run note", "location": "1"}], "the agent's run note is not in"),
        ([{"file": "T07-parse-slug.md", "location": "Scope"}], "T07-parse-slug.md is not in"),
    ],
    ids=["none", "blank", "unchanged", "no-location", "run-note", "ticket-text"],
)
def test_a_result_without_file_evidence_is_downgraded(
    inputs: ReviewInputs, result: str, evidence: Any, why: str
) -> None:
    first = checked(inputs, said(1, result, evidence=evidence), *ALL_MET[1:]).items[0]
    assert (first.result, first.evidence) == ("not_checked", ())
    assert first.downgraded is not None
    label = result.replace("_", " ")
    assert first.downgraded.startswith(f"the reviewer said {label}, but {why}")


def test_missing_evidence_is_downgraded_not_refused(inputs: ReviewInputs) -> None:
    entry = said(1)
    del entry["evidence"]
    assert checked(inputs, entry, *ALL_MET[1:]).items[0].result == "not_checked"


def test_a_committed_run_note_is_not_evidence(inputs: ReviewInputs) -> None:
    """SpoolHQ writes the run note into these files, so on a pull request's branch they
    can be in the change; they still only hold the agent's own claim."""
    note = "docs/progress/T07.md"
    inputs = dataclasses.replace(inputs, changed_files=("slugs.py", note))
    evidence = [{"file": note, "location": "1-3"}]
    first = checked(inputs, said(1, evidence=evidence), *ALL_MET[1:]).items[0]
    assert first.result == "not_checked"
    assert first.downgraded == f"the reviewer said met, but {note} holds run notes, not the work"


def test_one_usable_file_is_enough_and_the_rest_is_left_out(inputs: ReviewInputs) -> None:
    evidence = [{"file": "README.md", "location": "1"}, *CODE]
    first = checked(inputs, said(1, evidence=evidence), *ALL_MET[1:]).items[0]
    assert (first.result, first.evidence) == ("met", (Evidence("slugs.py", "parse_slug"),))


@pytest.mark.parametrize("spelling", ["./{}", "{root}/{}", " {} "])
def test_other_spellings_of_a_changed_path(inputs: ReviewInputs, spelling: str) -> None:
    file = spelling.format("slugs.py", root=inputs.worktree.as_posix())
    evidence = [{"file": file, "location": "4"}]
    first = checked(inputs, said(1, evidence=evidence), *ALL_MET[1:]).items[0]
    assert first.evidence == (Evidence("slugs.py", "4"),)


def test_gate_checked_items_take_the_gates_answer(inputs: ReviewInputs) -> None:
    inputs = dataclasses.replace(
        inputs, gate_checked={2: GateCheck(False, "acceptance"), 3: GateCheck(True, "lint")}
    )
    items = checked(inputs, said(1), said(2), said(3, "not_met", evidence=[])).items
    assert [(i.result, i.source) for i in items] == [
        ("met", "reviewer"),
        ("not_met", "gates"),
        ("met", "gates"),
    ]
    assert items[2].downgraded is None


# --- scope ---------------------------------------------------------------------------


def test_a_finding_in_the_change_is_kept(inputs: ReviewInputs) -> None:
    found = checked(inputs, *ALL_MET, scope=[{"file": "./slugs.py", "reason": "not\nasked"}])
    assert found.scope_findings == (ScopeFinding("slugs.py", "not asked"),)
    assert compute_verdict(found.items, found.scope_findings)[0] == "changes_requested"


def test_a_finding_outside_the_change_is_dropped_and_recorded(inputs: ReviewInputs) -> None:
    found = checked(inputs, *ALL_MET, scope=[{"file": "api.py", "reason": "backend"}])
    assert found.scope_findings == ()
    assert found.ignored == ("scope finding dropped: api.py is not in the change",)
    assert compute_verdict(found.items, found.scope_findings)[0] == "approved"


@pytest.mark.parametrize(
    "path",
    [
        "Plan.md",
        "docs/decisions/runloop.md",
        "DECISIONS.md",
        "PROGRESS.md",
        "docs/plan/T07-parse-slug.md",
        "tickets/T07.md",
    ],
)
def test_files_any_ticket_may_change_are_never_findings(inputs: ReviewInputs, path: str) -> None:
    inputs = dataclasses.replace(inputs, changed_files=("slugs.py", path))
    found = checked(inputs, *ALL_MET, scope=[{"file": path, "reason": "not asked"}])
    assert found.scope_findings == ()
    assert found.ignored == (f"scope finding dropped: {path} is always in scope",)


def test_the_allowance_covers_the_notes_files_and_nothing_near_them() -> None:
    notes = (
        "PROGRESS.md",
        "DECISIONS.md",
        ARCHIVE,
        "docs/decisions/api.md",
        "docs/progress/T07.md",
    )
    assert all(always_in_scope(path, "T07") for path in notes)
    own = [p for p in (*notes, "docs/spoolhq/PROGRESS.md") if always_in_scope(p, "T07", OWN)]
    assert own == ["docs/spoolhq/PROGRESS.md"]
    for path in ("docs/plan/T08-other.md", "docs/plan/T070-x.md", "src/T07-x.md", "docs/Plan.md"):
        assert not always_in_scope(path, "T07"), path


# --- dogfood run 2 -------------------------------------------------------------------


def test_a_frontend_ticket_that_changes_the_backend_api_is_sent_back(
    inputs: ReviewInputs,
) -> None:
    """Merged in run 2: every item was met, and nobody looked at the scope."""
    page, api = "frontend/src/pages/Revisions.tsx", "backend/app/api/revisions.py"
    inputs = dataclasses.replace(inputs, changed_files=(page, api))
    met = [said(n, evidence=[{"file": page, "location": "10-40"}]) for n in (1, 2, 3)]
    found = checked(inputs, *met, scope=[{"file": api, "reason": "a frontend-only ticket"}])
    assert [entry.result for entry in found.items] == ["met"] * 3
    verdict, rule = compute_verdict(found.items, found.scope_findings)
    assert (verdict, rule) == ("changes_requested", f"outside the ticket's scope: {api}")


def test_prose_never_decides_a_result(inputs: ReviewInputs) -> None:
    """Met with a reason saying it isn't: the field and the evidence decide, so it stays
    met with evidence in the change, and is not checked without."""
    reason = "This item is NOT met: the test is missing."
    kept = checked(inputs, said(1, reason=reason), *ALL_MET[1:])
    assert kept.items[0].result == "met"
    assert compute_verdict(kept.items, [])[0] == "approved"
    bare = checked(inputs, said(1, reason=reason, evidence=[]), *ALL_MET[1:])
    assert bare.items[0].result == "not_checked"
    assert compute_verdict(bare.items, [])[0] == "changes_requested"


def test_the_same_results_give_the_same_verdict(inputs: ReviewInputs) -> None:
    answer = [said(1), said(2, "not_met"), said(3, "not_checked", evidence=[])]
    first = checked(inputs, *answer, verdict="approve")
    second = checked(inputs, *answer[::-1], verdict="changes_requested")
    assert compute_verdict(first.items, ()) == compute_verdict(second.items, ())


# --- the plan's fault ----------------------------------------------------------------


def test_plan_problem_names_the_item_and_the_way_out() -> None:
    assert plan_problem([item(1, "met"), item(2, "not_met")]) is None
    bad = ItemVerdict(
        2, "Feels\nfast " + "x" * 300, "not_checked", "r", "reviewer", (), "it named no file"
    )
    message = plan_problem([item(1, "met"), bad])
    assert message is not None
    assert message.startswith('the review could not verify "Done when" item 2 "Feels')
    assert "it named no file" in message and "\n" not in message and "x" * 200 not in message
    assert message.endswith("or unblock the ticket with a note")


# --- the coverage report -------------------------------------------------------------

REPORT = "backend/coverage.xml"
FIGURE = "Coverage for app/services is above 90 %"
PLAIN = "The service handles an empty list"
ONLY_FIGURES = f"{REPORT} is evidence only for an item that states a coverage figure"


@pytest.mark.parametrize(
    ("text", "report", "file", "location", "result", "expected", "why"),
    [
        (FIGURE, REPORT, REPORT, "12-40", "met", "met", None),
        (FIGURE, REPORT, f"./{REPORT}", "12-40", "met", "met", None),
        (FIGURE, REPORT, REPORT, "12-40", "not_met", "not_met", None),
        (FIGURE, REPORT, REPORT, "", "met", "not_checked", "gave no line range"),
        (FIGURE, None, REPORT, "12-40", "met", "not_checked", f"{REPORT} is not in the change"),
        ("COVERAGE is at least 80%", REPORT, REPORT, "3", "met", "met", None),
        (PLAIN, REPORT, REPORT, "12-40", "met", "not_checked", ONLY_FIGURES),
        ("Coverage is good", REPORT, REPORT, "12-40", "met", "not_checked", ONLY_FIGURES),
        ("Discoverage of 3 parts", REPORT, REPORT, "1", "met", "not_checked", ONLY_FIGURES),
        (PLAIN, REPORT, "slugs.py", "1-9", "met", "met", None),
        (FIGURE, REPORT, "other.xml", "1-9", "met", "not_checked", "other.xml is not in the"),
    ],
)
def test_the_coverage_report_is_evidence_only_for_a_coverage_figure(
    inputs: ReviewInputs,
    text: str,
    report: str | None,
    file: str,
    location: str,
    result: str,
    expected: str,
    why: str | None,
) -> None:
    inputs = dataclasses.replace(inputs, done_when=(text,), coverage_report=report)
    evidence = [{"file": file, "location": location}]
    [found] = checked(inputs, said(1, result, evidence=evidence)).items
    assert found.result == expected
    if why is None:
        assert found.downgraded is None
        assert found.evidence == (Evidence(file.removeprefix("./"), location),)
    else:
        assert why in (found.downgraded or "")


def test_the_coverage_report_is_never_a_scope_finding(inputs: ReviewInputs) -> None:
    inputs = dataclasses.replace(inputs, coverage_report=REPORT)
    found = checked(inputs, *ALL_MET, scope=[{"file": REPORT, "reason": "not asked for"}])
    assert found.scope_findings == ()
    assert found.ignored == (f"scope finding dropped: {REPORT} is not in the change",)

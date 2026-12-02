"""``unanchored_criteria``: reported per ticket, never blocking approval (T69)."""

import json
import threading
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PlannedTicket,
    approve_plan,
    generate_plan,
    plan_overview,
    render_draft,
)
from spoolhq.services.planner.criteria import has_literal, unanchored
from spoolhq.services.tickets import list_tickets, parse_ticket, render_ticket
from tests.conftest import dashboard_plan, plan_transcript

PROSE = ["Handle incompatible revision pairs with a clear client error", "`just test` passes"]


def ticket(ticket_id: str, done_when: list[str], needs: str | None = None) -> dict[str, object]:
    planned: dict[str, object] = {
        "id": ticket_id,
        "title": f"Compare revisions {ticket_id}",
        "phase": 0,
        "purpose": "Compare two revisions of a part.",
        "estimate_h": 2,
        "scope": ["GET /api/compare returns the peak delta between two revisions"],
        "done_when": done_when,
    }
    if needs:
        planned["needs_examples"] = needs
    return planned


def write_plan(projects_dir: Path, home: Path, *tickets: dict[str, object]) -> None:
    runner = FakeRunner(plan_transcript(home / "plan.jsonl", {"tickets": list(tickets)}))
    result = generate_plan(
        "demo", runner, projects_dir=projects_dir, home=home, cancel=threading.Event()
    )
    assert result.error is None, result.error


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("returns a peak of 19.9", True),
        ('comparing "rev1" to rev2', True),
        ("returns 200", True),
        ("delta of +2.1 mm", True),
        ("named 'Bracket'", True),
        ("“curly” quotes", True),
        ("handles errors clearly", False),
        ("depends on T05 and rev1", False),
        ("the user's file isn't changed", False),
    ],
)
def test_what_counts_as_a_literal(text: str, found: bool) -> None:
    assert has_literal(text) is found


def test_only_checkable_scopes_without_literals_are_unanchored() -> None:
    assert unanchored("an endpoint that reads the CSV", PROSE)
    assert not unanchored("an endpoint", ['returns 200 for "rev1"', "`just test` passes"])
    assert not unanchored("Write the README intro", PROSE)  # nothing determinable
    assert not unanchored("an endpoint", [])  # missing_done_when's problem
    # The test-command item never counts, even when its command has a digit.
    assert unanchored("the CSV import", ["Imports work", "`python3 -m pytest` passes"])


def test_a_prose_ticket_is_reported_and_an_anchored_one_is_not(
    plan_project: Path, projects_dir: Path, home: Path
) -> None:
    write_plan(
        projects_dir,
        home,
        ticket("T01", PROSE, needs="the expected status for an incompatible pair"),
        ticket("T02", ["Comparing rev1 to rev2 for Bracket returns a peak delta of 19.9"]),
        ticket("T03", ['Comparing "rev1" with itself is refused']),
    )

    overview = plan_overview("demo", projects_dir=projects_dir)
    assert overview.problems == ()
    [warning] = overview.warnings
    assert (warning.code, warning.ticket_ids) == ("unanchored_criteria", ("T01",))
    assert warning.message == (
        "T01: no 'Done when' item names a concrete value; "
        "the planner needs: the expected status for an incompatible pair"
    )


def test_an_unanchored_plan_is_approved_and_the_flag_survives(
    plan_project: Path, projects_dir: Path, home: Path
) -> None:
    needs = "the expected status for an incompatible pair"
    write_plan(projects_dir, home, ticket("T01", PROSE, needs=needs), ticket("T02", PROSE))
    folder = plan_project / "tickets"
    # The user anchors T02 while reviewing; its flag clears at approval.
    t02 = next(folder.glob("T02-*.md"))
    t02.write_text(t02.read_text("utf-8").replace("clear client error", "400 error"), "utf-8")

    assert approve_plan("demo", projects_dir=projects_dir) == ("T01", "T02")

    t01, t02_ticket = list_tickets("demo", projects_dir=projects_dir).tickets
    assert (t01.meta.status, t01.meta.unanchored_criteria, t01.meta.needs_examples) == (
        "ready",
        True,
        needs,
    )
    assert (t02_ticket.meta.status, t02_ticket.meta.unanchored_criteria) == ("ready", False)
    assert [w.ticket_ids for w in plan_overview("demo", projects_dir=projects_dir).warnings] == [
        ("T01",)
    ]


def test_needs_examples_round_trips_through_the_ticket_file() -> None:
    raw = {**dashboard_plan()["tickets"][6], "needs_examples": "  the row count of\nrevs.csv "}
    planned = PlannedTicket.model_validate_json(json.dumps(raw))
    assert planned.needs_examples == "the row count of revs.csv"
    text = render_draft(planned, "just test")
    parsed = parse_ticket(text, "T07-ingestion-and-sync.md")

    assert parsed.meta.needs_examples == "the row count of revs.csv"
    assert render_ticket(parsed) == text
    blank = PlannedTicket.model_validate_json(json.dumps({**raw, "needs_examples": " "}))
    assert blank.needs_examples is None
    assert "needs_examples" not in render_draft(blank, "just test")

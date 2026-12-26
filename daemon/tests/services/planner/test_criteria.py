"""``unanchored_criteria``: a generated ticket needs a literal or a stated reason (T69)."""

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
from spoolhq.services.planner.criteria import has_literal, ticket_unanchored, unanchored
from spoolhq.services.tickets import list_tickets, parse_ticket, render_ticket
from tests.conftest import dashboard_plan, plan_transcript

PROSE = ["Handle incompatible revision pairs with a clear client error", "`just test` passes"]


def ticket(
    ticket_id: str, done_when: list[str], needs: str | None = None, scope: str | None = None
) -> dict[str, object]:
    planned: dict[str, object] = {
        "id": ticket_id,
        "title": f"Compare revisions {ticket_id}",
        "phase": 0,
        "purpose": "Compare two revisions of a part.",
        "estimate_h": 2,
        "scope": [scope or "Read the Bracket CSVs under Inputs and return the peak delta"],
        "done_when": [{"text": text, "check": "diff"} for text in done_when],
        "interface": [],  # declared, so only T69's warning is in play here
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
        ("records **not_checked** in the run", True),
        # SpoolHQ's own T06, T67 and T69 phrasings.
        ("On the dashboard plan, `next_ready()` returns T01, then T02 once T01 is done", True),
        ("A template that declares `format`, `smoke` or `start` is contract-checked", True),
        ("A smoke command that outlives `gates.smoke.timeout_s` is stopped", True),
        ("A plan whose ticket has only prose criteria is reported as `unanchored_criteria`", True),
        ("handles errors clearly", False),
        ("depends on T05 and rev1", False),
        ("Done once T07 lands", False),
        ('the ticket `T05` or **T12** or "T07"', False),
        ("the user's file isn't changed", False),
    ],
)
def test_what_counts_as_a_literal(text: str, found: bool) -> None:
    assert has_literal(text) is found


def test_flagged_only_with_neither_a_literal_nor_a_reason() -> None:
    assert unanchored(PROSE, None)
    assert unanchored(PROSE, "")
    assert unanchored(["Ships after `T07`", "`just test` passes"], None)  # an id never counts
    assert not unanchored(["Returns a peak of 19.9", "`just test` passes"], None)
    assert not unanchored(PROSE, "UI layout only; no data-dependent behaviour")
    assert not unanchored([], None)  # missing_done_when's problem
    # The test-command item never counts, even when its command has a digit.
    assert unanchored(["Imports work", "`python3 -m pytest` passes"], None)


def test_a_ticket_file_without_needs_examples_is_exempt() -> None:
    hand_written = parse_ticket(
        "---\nid: T01\ntitle: Old\nphase: 0\nstatus: ready\nestimate_h: 2\n---\n\n"
        "## Done when\n- [ ] Handle errors clearly\n",
        "T01-old.md",
    )
    assert hand_written.meta.needs_examples is None
    assert not ticket_unanchored(hand_written)


def test_each_generated_ticket_is_checked_and_named(
    plan_project: Path, projects_dir: Path, home: Path
) -> None:
    write_plan(
        projects_dir,
        home,
        ticket("T01", PROSE),
        ticket("T02", ["Comparing rev1 to rev2 for Bracket returns a peak delta of 19.9"]),
        ticket("T03", ["Comparing `rev1` with itself is refused"]),
        ticket("T04", PROSE, needs="UI layout only; no data-dependent behaviour"),
        ticket("T05", ["Ships after T01"]),
    )

    overview = plan_overview("demo", projects_dir=projects_dir)
    assert overview.problems == ()
    assert [(w.code, w.ticket_ids) for w in overview.warnings] == [
        ("unanchored_criteria", ("T01",)),
        ("unanchored_criteria", ("T05",)),
        ("small_tickets", ()),
    ]
    assert overview.warnings[0].message == (
        "T01: no 'Done when' item names a concrete value and no reason is given"
    )
    flags = {
        t.id: t.meta.unanchored_criteria
        for t in list_tickets("demo", projects_dir=projects_dir).tickets
    }
    assert flags == {"T01": True, "T02": False, "T03": False, "T04": False, "T05": True}


def test_an_unanchored_plan_is_approved_and_the_flag_is_recomputed(
    plan_project: Path, projects_dir: Path, home: Path
) -> None:
    write_plan(projects_dir, home, ticket("T01", PROSE), ticket("T02", PROSE))
    folder = plan_project / "tickets"
    # The user anchors T02 while reviewing; its flag clears at approval.
    t02 = next(folder.glob("T02-*.md"))
    t02.write_text(t02.read_text("utf-8").replace("clear client error", "400 error"), "utf-8")

    assert approve_plan("demo", projects_dir=projects_dir) == ("T01", "T02")

    t01, t02_ticket = list_tickets("demo", projects_dir=projects_dir).tickets
    assert (t01.meta.status, t01.meta.unanchored_criteria) == ("ready", True)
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
    # Blank is written as an empty key: it still marks the ticket as generated.
    blank = PlannedTicket.model_validate_json(json.dumps({**raw, "needs_examples": " "}))
    assert blank.needs_examples is None
    assert parse_ticket(render_draft(blank, "just test"), "T07-x.md").meta.needs_examples == ""

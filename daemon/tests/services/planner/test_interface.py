"""T83: each generated ticket names the interface it creates, and the plan says when not."""

import json
import threading
from pathlib import Path

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PlannedTicket,
    approve_plan,
    author_cases,
    generate_plan,
    plan_overview,
    render_draft,
)
from spoolhq.services.planner.acceptance import render_acceptance_prompt
from spoolhq.services.planner.criteria import interface_warnings
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.tickets import list_tickets, parse_ticket
from tests.conftest import plan_transcript

ROUTE = (
    "GET /api/revisions/{id} → 200 {id, part, revision, threshold_mm, ceiling_hz};"
    " 404 {detail} for an unknown id"
)


def planned(ticket_id: str, interface: list[str] | None, **extra: object) -> dict[str, object]:
    raw: dict[str, object] = {
        "id": ticket_id,
        "title": f"Revisions {ticket_id}",
        "phase": 0,
        "purpose": "Serve one revision of a part.",
        "estimate_h": 2,
        "scope": ["Add the revision route"],
        "done_when": [
            {"text": "GET /api/revisions/rev1 returns 200 with threshold_mm 15", "check": "diff"}
        ],
        **extra,
    }
    if interface is not None:
        raw["interface"] = interface
    return raw


def draft(raw: dict[str, object]) -> str:
    return render_draft(PlannedTicket.model_validate_json(json.dumps(raw)), "just test")


def plan(projects_dir: Path, home: Path, name: str, *tickets: dict[str, object]) -> None:
    runner = FakeRunner(plan_transcript(home / f"{name}.jsonl", {"tickets": list(tickets)}))
    result = generate_plan(
        "demo", runner, projects_dir=projects_dir, home=home, cancel=threading.Event()
    )
    assert result.error is None, result.error


def warned(projects_dir: Path) -> list[tuple[str, tuple[str, ...]]]:
    overview = plan_overview("demo", projects_dir=projects_dir)
    return [(w.code, w.ticket_ids) for w in overview.warnings if w.code == "undeclared_interface"]


def test_the_interface_round_trips_through_the_ticket_file() -> None:
    text = draft(planned("T01", [f"  {ROUTE}\n", "uv run sim show <id> → prints the revision"]))
    ticket = parse_ticket(text, "T01-x.md")
    assert f"## Interface\n- {ROUTE}\n- uv run sim show <id> → prints the revision\n" in text
    assert text.index("## Scope") < text.index("## Interface") < text.index("## Done when")
    assert interface_warnings([ticket]) == []

    none = parse_ticket(draft(planned("T02", [])), "T02-x.md")
    assert "## Interface\n- No external interface.\n" in none.body
    assert interface_warnings([none]) == []

    left_out = parse_ticket(draft(planned("T03", None)), "T03-x.md")
    assert "## Interface" not in left_out.body


def test_a_crlf_ticket_file_still_declares_its_interface() -> None:
    text = draft(planned("T01", [ROUTE])).replace("\n", "\r\n")
    assert interface_warnings([parse_ticket(text, "T01-x.md")]) == []


def test_a_ticket_without_an_interface_is_reported_by_its_title() -> None:
    left_out = parse_ticket(draft(planned("T03", None)), "T03-x.md")
    emptied = parse_ticket(draft(planned("T04", [ROUTE])).replace(f"- {ROUTE}\n", "\n"), "T04-x.md")
    hand_written = parse_ticket(
        draft(planned("T05", None)).replace("needs_examples: ''\n", ""), "T05-x.md"
    )
    assert hand_written.meta.needs_examples is None

    problems = interface_warnings([left_out, emptied, hand_written])
    assert [(p.code, p.ticket_ids) for p in problems] == [
        ("undeclared_interface", ("T03",)),
        ("undeclared_interface", ("T04",)),
    ]
    assert problems[0].message.startswith("T03 · Revisions T03: no interface declared")


def test_a_plan_with_an_undeclared_interface_is_flagged_and_still_approved(
    plan_project: Path, projects_dir: Path, home: Path
) -> None:
    plan(projects_dir, home, "a", planned("T01", [ROUTE]), planned("T02", None), planned("T03", []))
    overview = plan_overview("demo", projects_dir=projects_dir)
    assert overview.problems == ()
    assert warned(projects_dir) == [("undeclared_interface", ("T02",))]

    assert approve_plan("demo", projects_dir=projects_dir) == ("T01", "T02", "T03")


def test_an_edited_interface_survives_a_replan_and_a_reapproval(
    plan_project: Path, projects_dir: Path, home: Path
) -> None:
    plan(projects_dir, home, "a", planned("T01", [ROUTE]), planned("T02", []))
    t01 = next((plan_project / "tickets").glob("T01-*.md"))
    edited = t01.read_text("utf-8").replace("{id}", "{revision_id}")
    t01.write_text(edited, "utf-8")

    # A re-plan keeps the edited draft (its id is taken) and replaces the untouched one.
    plan(projects_dir, home, "b", planned("T02", ["X /y"]), planned("T03", ["GET /api/other"]))
    assert t01.read_text("utf-8") == edited
    tickets = {t.id: t for t in list_tickets("demo", projects_dir=projects_dir).tickets}
    assert "- X /y" in tickets["T02"].body

    approve_plan("demo", projects_dir=projects_dir)
    # A later plan adds T04; approving it again leaves T01's interface as edited.
    plan(projects_dir, home, "c", planned("T04", ["DELETE /api/revisions/{id} → 204"]))
    approve_plan("demo", projects_dir=projects_dir)
    t01_now = next(
        t for t in list_tickets("demo", projects_dir=projects_dir).tickets if t.id == "T01"
    )
    assert "GET /api/revisions/{revision_id} → 200" in t01_now.body
    assert t01_now.meta.status == "ready"


def test_the_authoring_pass_is_given_the_declared_route_and_keeps_its_case(
    workspace: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = "just test"
    settings.commands.start = "just start"
    save_project(settings, projects_dir=projects_dir)
    settings = load_project("demo", projects_dir=projects_dir)
    ticket = parse_ticket(draft(planned("T01", [ROUTE])), "T01-x.md")

    prompt = render_acceptance_prompt(
        ticket,
        None,
        (),
        commands=["just test"],
        has_start=True,
        max_chars=100_000,
        evidence_chars=10_000,
    )
    ticket_block = prompt[prompt.index("<ticket>") : prompt.index("</ticket>")]
    assert f"## Interface\n- {ROUTE}" in ticket_block
    assert "assert the routes and commands it declares" in prompt

    case = (
        "items: [{item: 1, assertions: [a]}]\n"
        "cases:\n  - name: rev1 threshold\n    item: 1\n    asserts: [1]\n    http: {method: GET,"
        " path: /api/revisions/rev1, status: 200, json: {threshold_mm: 15}}\n"
    )
    runner = FakeRunner(plan_transcript(tmp_path / "a.jsonl", f"<cases>\n{case}</cases>"))
    found = author_cases(settings, ticket, runner, spec=None, home=home, cancel=threading.Event())
    assert found.error is None and found.declined == ()
    assert [c.http.path for c in found.cases if c.http] == ["/api/revisions/rev1"]

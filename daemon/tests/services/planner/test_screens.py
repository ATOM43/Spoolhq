"""Which ticket builds which screen (T104): the checks on the answer, and on the draft."""

import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner, Outcome
from spoolhq.services.planner import (
    PLAN_FILE,
    PlanInvalid,
    PlanResult,
    approve_plan,
    generate_plan,
    plan_overview,
)
from spoolhq.services.planner.model import PlannedTicket
from spoolhq.services.planner.screens import assign_screens
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.projects.agent_settings import Budget
from spoolhq.services.tickets import Ticket, list_tickets, parse_ticket
from spoolhq.services.uispec import parse_ui_spec
from tests.conftest import REVIEW_FIXTURES, commit_file, plan_transcript, run_git


def spec(shell: str = "new") -> str:
    source = "" if shell == "new" else "source: app/Shell.tsx\n"
    text = "A header." if shell != "changed" else "### Today\nA header.\n\n### Change\nA link."
    return f"""# UI spec

## Shell
status: {shell}
{source}
{text}

## Screen: compare
route: /compare
status: existing
source: app/Compare.tsx
reference: none

## Screen: demands
route: /demands
status: new
from: compare
reference: none

A table.

## Screen: revisions
route: /revisions
status: new
from: compare
reference: none

A list.
"""


def item(ticket_id: str, *deps: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": ticket_id,
        "title": f"Build {ticket_id}",
        "phase": 0,
        "purpose": "Needed.",
        "depends_on": list(deps),
        "estimate_h": 2,
        "scope": ["Do it"],
        "done_when": [{"text": "`f(1)` returns 2", "check": "diff"}],
        "interface": [],
        **fields,
    }


def shell(ticket_id: str, *deps: str, **fields: Any) -> dict[str, Any]:
    return item(ticket_id, *deps, ui_shell=True, **fields)


def good() -> list[dict[str, Any]]:
    return [
        shell("T01"),
        item("T02", "T01", screens=["demands"]),
        item("T03", "T02", screens=["revisions"]),
    ]


def partial() -> list[dict[str, Any]]:
    """``good`` without a ticket for ``revisions``."""
    return good()[:2]


Plan = Callable[..., tuple[PlanResult, FakeRunner]]


@pytest.fixture
def plan(
    ui_project: Path,
    git_repo: Path,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
    git_identity: None,
) -> Plan:
    """Plans ``demo`` with a UI spec, the planner answering with each of ``answers``: tickets,
    a text or a transcript."""
    count = 0
    (git_repo / "app").mkdir()
    for source in ("app/Shell.tsx", "app/Compare.tsx"):
        commit_file(git_repo, source, "x\n", "today's app")

    def run(
        *answers: list[dict[str, Any]] | str | Path,
        ui: str | None = "",
        before: Callable[[], object] | None = None,
    ) -> tuple[PlanResult, FakeRunner]:
        nonlocal count
        files = []
        for answer in answers:
            count += 1
            if isinstance(answer, Path):
                files.append(answer)
                continue
            data = answer if isinstance(answer, str) else {"tickets": answer}
            files.append(plan_transcript(tmp_path / f"p{count}.jsonl", data))
        runner = FakeRunner(files)
        text = spec() if ui == "" else ui
        if text is not None:
            (ui_project / "UI.md").write_text(text, encoding="utf-8")
        result = generate_plan(
            "demo",
            runner,
            projects_dir=projects_dir,
            home=home,
            cancel=threading.Event(),
            ui_spec=text,
            on_event=lambda event: before() if before else None,
        )
        return result, runner

    return run


@pytest.fixture
def tickets(projects_dir: Path) -> Callable[[], dict[str, Ticket]]:
    def read() -> dict[str, Ticket]:
        listing = list_tickets("demo", projects_dir=projects_dir)
        assert listing.invalid == []
        return {ticket.id: ticket for ticket in listing.tickets}

    return read


Tickets = Callable[[], dict[str, Ticket]]


def write(project: Path, ticket_id: str, status: str = "ready", extra: str = "") -> Path:
    path = project / "tickets" / f"{ticket_id}-x.md"
    path.write_text(
        f"---\nid: {ticket_id}\ntitle: Mine\nphase: 0\nstatus: {status}\nestimate_h: 2\n{extra}"
        "---\n\n## Done when\n- [ ] ok\n",
        encoding="utf-8",
    )
    return path


def warnings(projects_dir: Path) -> list[tuple[str, str]]:
    found = plan_overview("demo", projects_dir=projects_dir).warnings
    return [(w.code, w.message) for w in found if w.code in ("uncovered_screens", "ui_shell")]


UNCOVERED = ("uncovered_screens", "No ticket builds: revisions")


# --- the answer -------------------------------------------------------------------------


def test_a_correct_plan_is_written_with_both_fields(
    plan: Plan, tickets: Tickets, ui_project: Path, projects_dir: Path
) -> None:
    result, runner = plan(good())
    assert (result.error, result.attempts, result.fixed) == (None, 1, ())
    found = tickets()
    assert [(t.meta.screens, t.meta.ui_shell) for t in found.values()] == [
        ([], True),
        (["demands"], False),
        (["revisions"], False),
    ]
    texts = [next((ui_project / "tickets").glob(f"{i}-*")).read_text("utf-8") for i in found]
    assert "screens" not in texts[0] and "ui_shell: true\n" in texts[0]
    assert "screens: [demands]\n" in texts[1] and "ui_shell" not in texts[1]
    assert '"screens": ["…"],' in runner.calls[0][0]
    assert json.loads((ui_project / PLAN_FILE).read_text("utf-8"))["ui_spec"] == {"done": []}
    assert warnings(projects_dir) == []
    assert approve_plan("demo", projects_dir=projects_dir) == ("T01", "T02", "T03")


def test_an_unknown_screen_is_asked_again_and_twice_ends_the_plan(
    plan: Plan, tickets: Tickets
) -> None:
    bad = [*partial(), item("T03", "T01", screens=["revision"])]
    error = "T03: unknown screen 'revision'; the UI spec has: compare, demands, revisions"
    result, runner = plan(bad, good())
    assert result.error is None and f"- {error}\n" in runner.calls[1][0]
    # The one retry also asks for the screen that is missing because of it.
    assert "no ticket names 'revisions'" in runner.calls[1][0]
    result, _ = plan(bad, bad)
    assert result.error is not None and error in result.error
    assert set(tickets()) == {"T01", "T02", "T03"}  # the first plan's


@pytest.mark.parametrize("status", ["new", "changed"])
@pytest.mark.parametrize(
    ("builders", "error"),
    [((), "but no ticket builds it"), (("T01", "T02"), "T01, T02: only one ticket builds the app")],
)
def test_exactly_one_ticket_builds_the_shell(
    plan: Plan, status: str, builders: tuple[str, ...], error: str
) -> None:
    bad = [{**t, "ui_shell": t["id"] in builders} for t in good()]
    result, runner = plan(bad, good(), ui=spec(status))
    assert result.error is None and error in runner.calls[1][0]
    result, _ = plan(bad, bad, ui=spec(status))
    assert error in (result.error or "")


def test_an_existing_shell_gets_no_ticket(plan: Plan, tickets: Tickets) -> None:
    result, _ = plan(good(), ui=spec("existing"))
    assert (result.error, result.attempts) == (None, 1)
    assert result.fixed == ("T01: the app shell exists already, removed its ui_shell",)
    assert not any(t.meta.ui_shell for t in tickets().values())


def test_a_ticket_with_screens_waits_for_a_new_shell(plan: Plan, tickets: Tickets) -> None:
    loose = [
        shell("T01"),
        item("T02", screens=["demands"]),
        item("T03", "T02", screens=["revisions"]),
        item("T04"),
    ]
    result, _ = plan(loose)
    assert result.error is None and result.attempts == 1
    assert result.fixed == ("T02 now depends on T01, which builds the app shell",)
    assert [t.meta.depends_on for t in tickets().values()] == [[], ["T01"], ["T02"], []]


def test_nothing_waits_for_a_changed_shell(plan: Plan, tickets: Tickets) -> None:
    loose = [shell("T01"), item("T02", screens=["demands", "revisions"])]
    result, _ = plan(loose, ui=spec("changed"))
    assert (result.error, result.fixed) == (None, ())
    assert tickets()["T02"].meta.depends_on == []


def test_a_shell_that_waits_for_a_screen_is_an_error(plan: Plan) -> None:
    cycle = [
        item("T01", screens=["demands", "revisions"]),
        item("T02", "T01"),
        shell("T03", "T02"),
    ]
    result, _ = plan(cycle, cycle)
    assert result.error == (
        "planner output invalid: T01: has screens, so it must depend on T03, which builds the app"
        " shell, but T03 depends on T01"
    )


def test_an_existing_screen_is_removed_and_the_ticket_stays(plan: Plan, tickets: Tickets) -> None:
    result, _ = plan([*good(), item("T04", screens=["compare"])])
    assert (result.error, result.attempts) == (None, 1)
    assert result.fixed == ("T04: 'compare' exists already, removed from its screens",)
    assert tickets()["T04"].meta.screens == [] and tickets()["T04"].meta.depends_on == []


def test_a_setup_ticket_has_no_screens() -> None:
    parsed = parse_ui_spec(spec()).spec
    first = PlannedTicket.model_validate_json(json.dumps(item("T01", screens=["demands"])))
    rest = PlannedTicket.model_validate_json(json.dumps(shell("T02", screens=["revisions"])))
    found = assign_screens([first, rest], [], parsed, setup="T01").errors
    assert "T01: sets the project up, so it can't have `screens` or `ui_shell`" in found[0]
    assert assign_screens([first, rest], [], parsed).errors == ()


# --- a screen without a ticket ----------------------------------------------------------


def test_an_uncovered_screen_is_asked_for_once(
    plan: Plan, tickets: Tickets, projects_dir: Path
) -> None:
    result, runner = plan(partial(), good())
    assert (result.error, result.attempts) == (None, 2)
    assert "- no ticket names 'revisions' in its `screens`" in runner.calls[1][0]
    assert set(tickets()) == {"T01", "T02", "T03"} and warnings(projects_dir) == []


def test_a_second_answer_that_leaves_it_out_is_written_with_a_warning(
    plan: Plan, tickets: Tickets, projects_dir: Path
) -> None:
    result, runner = plan(partial(), [*partial(), item("T03")])
    assert result.error is None and len(runner.calls) == 2
    assert set(tickets()) == {"T01", "T02", "T03"}
    assert warnings(projects_dir) == [UNCOVERED]
    assert len(approve_plan("demo", projects_dir=projects_dir)) == 3  # never blocks


UNCHECKED = [*good(), item("T04", done_when=["`f(1)` returns 2"])]


@pytest.mark.parametrize(
    "second",
    ["no plan", [item("T01", "T09")], UNCHECKED, REVIEW_FIXTURES / "usage_limited.jsonl"],
    ids=["unreadable", "invalid", "bad check", "ended early"],
)
def test_a_worse_second_answer_leaves_the_first_plan(
    plan: Plan, tickets: Tickets, projects_dir: Path, second: Any
) -> None:
    result, _ = plan(partial(), second)
    assert (result.error, result.outcome, result.rejected) == (None, Outcome.COMPLETED, ())
    assert result.attempts == 2 and set(tickets()) == {"T01", "T02"}
    assert warnings(projects_dir) == [UNCOVERED]


def test_the_first_plan_is_written_when_the_budget_is_used_up(
    plan: Plan, tickets: Tickets, projects_dir: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.agents.budget_per_ticket = Budget(tokens=1250)
    save_project(settings, projects_dir=projects_dir)
    result, runner = plan(partial())
    assert result.error is None and len(runner.calls) == 1 and set(tickets()) == {"T01", "T02"}


def test_a_first_answer_with_other_problems_is_never_used(plan: Plan, tickets: Tickets) -> None:
    result, _ = plan([shell("T01"), item("T02", "T01", done_when=["x"])], "no plan")
    assert "no <plan> block" in (result.error or "") and tickets() == {}


# --- kept tickets -----------------------------------------------------------------------


def test_an_open_kept_ticket_counts_and_a_done_one_does_not(
    plan: Plan, ui_project: Path, projects_dir: Path
) -> None:
    path = write(ui_project, "T01", extra="screens: [revisions]\nui_shell: true\n")
    before = path.read_bytes()
    result, runner = plan([item("T02", screens=["demands"])])
    assert (result.error, result.attempts) == (None, 1)
    assert result.fixed == ("T02 now depends on T01, which builds the app shell",)
    assert "; screens: revisions; ui_shell: true\n" in runner.calls[0][0]
    assert path.read_bytes() == before and warnings(projects_dir) == []

    result, _ = plan([shell("T02", screens=["demands"])], [item("T02", screens=["demands"])])
    assert result.error is None and result.attempts == 2  # a second shell ticket

    # It counts for the draft that was made while it was open, not for the next plan.
    path.write_text(path.read_text("utf-8").replace("status: ready", "status: done"), "utf-8")
    assert warnings(projects_dir) == []
    again = [shell("T02", screens=["demands"])]
    result, runner = plan(again, again)
    assert result.error is None and "no ticket names 'revisions'" in runner.calls[1][0]
    assert warnings(projects_dir) == [UNCOVERED]


def test_an_added_dependency_follows_a_new_number(
    plan: Plan, tickets: Tickets, ui_project: Path
) -> None:
    taken = {"T01": False}

    def add() -> None:  # someone writes T01 while the planner works
        if not taken["T01"]:
            taken["T01"] = True
            write(ui_project, "T01")

    result, _ = plan([shell("T01"), item("T02", screens=["demands", "revisions"])], before=add)
    assert result.renumbered == ("T01 is now T03: the number was taken while planning",)
    assert result.fixed == ("T02 now depends on T03, which builds the app shell",)
    assert tickets()["T02"].meta.depends_on == ["T03"] and tickets()["T03"].meta.ui_shell


# --- the draft against UI.md as it is now -----------------------------------------------


def test_a_screen_that_left_ui_md_blocks_approval(
    plan: Plan, ui_project: Path, projects_dir: Path
) -> None:
    plan(good())
    ui = ui_project / "UI.md"
    ui.write_text(spec().replace("Screen: demands", "Screen: demand"), encoding="utf-8")
    before = {p.name: p.read_bytes() for p in (ui_project / "tickets").iterdir()}
    message = (
        "T02 names the screen 'demands', which UI.md doesn't have."
        " Fix the id in the ticket file, or generate the plan again"
    )
    [problem] = plan_overview("demo", projects_dir=projects_dir).problems
    assert (problem.code, problem.ticket_ids, problem.message) == (
        "unknown_screen",
        ("T02",),
        message,
    )
    assert warnings(projects_dir) == [("uncovered_screens", "No ticket builds: demand")]
    with pytest.raises(PlanInvalid) as refused:
        approve_plan("demo", projects_dir=projects_dir)
    assert refused.value.problems == (problem,)
    assert {p.name: p.read_bytes() for p in (ui_project / "tickets").iterdir()} == before
    ui.write_text(spec(), encoding="utf-8")
    assert len(approve_plan("demo", projects_dir=projects_dir)) == 3


def test_an_edited_ticket_gives_a_shell_warning(
    plan: Plan, ui_project: Path, projects_dir: Path
) -> None:
    plan(good())
    first, second = (next((ui_project / "tickets").glob(f"{i}-*")) for i in ("T01", "T02"))
    text = second.read_text("utf-8")
    second.write_text(text.replace("depends_on: [T01]", "depends_on: []"), "utf-8")
    loose = "has screens but doesn't depend on T01, which builds the app shell; add T01 to its"
    assert warnings(projects_dir) == [
        ("ui_shell", f"T02 {loose} depends_on"),
        ("ui_shell", f"T03 {loose} depends_on"),
    ]
    second.write_text(text.replace("screens:", "ui_shell: true\nscreens:"), "utf-8")
    two = "T01, T02: more than one ticket builds the app shell"
    assert warnings(projects_dir) == [("ui_shell", two)]
    second.write_text(text, "utf-8")
    first.write_text(first.read_text("utf-8").replace("ui_shell: true\n", ""), "utf-8")
    [(code, message)] = warnings(projects_dir)
    assert code == "ui_shell" and message.startswith("No ticket builds the app shell, which is new")
    assert plan_overview("demo", projects_dir=projects_dir).problems == ()


def test_a_ticket_added_after_the_plan_was_built_gives_no_warning(
    plan: Plan, ui_project: Path, projects_dir: Path
) -> None:
    plan(good())
    approve_plan("demo", projects_dir=projects_dir)
    for path in (ui_project / "tickets").iterdir():
        path.write_text(path.read_text("utf-8").replace("status: ready", "status: done"), "utf-8")
    write(ui_project, "T04", "draft")
    assert warnings(projects_dir) == []


@pytest.mark.parametrize(
    ("why", "error"),
    [
        ("old draft", None),
        ("switched off", None),
        ("no file", "the file is missing or empty"),
        ("not text", "cannot read"),
        ("errors", "Shell, line 1: must not be empty"),
        ("no image", "the reference 'docs/gone.png' doesn't exist"),
    ],
)
def test_a_draft_without_a_usable_spec(
    plan: Plan, ui_project: Path, git_repo: Path, projects_dir: Path, why: str, error: str | None
) -> None:
    plan(partial(), partial())
    ui = ui_project / "UI.md"
    ui.write_text(spec().replace("Screen: demands", "Screen: demand"), encoding="utf-8")
    assert len(warnings(projects_dir)) == 1
    if why == "old draft":
        record = json.loads((ui_project / PLAN_FILE).read_text("utf-8"))
        del record["ui_spec"]
        (ui_project / PLAN_FILE).write_text(json.dumps(record), encoding="utf-8")
    elif why == "no file":
        ui.unlink()
    elif why == "not text":
        ui.write_bytes(b"\xff\xfe")
    elif why == "no image":
        ui.write_text(spec().replace("reference: none", "reference: docs/gone.png (current)", 1))
    elif why == "errors":
        ui.write_text("## Shell\n", encoding="utf-8")
    else:
        settings = load_project("demo", projects_dir=projects_dir)
        settings.context.ui_spec = False
        save_project(settings, projects_dir=projects_dir)
    problems = plan_overview("demo", projects_dir=projects_dir).problems
    head = run_git(git_repo, "rev-parse", "main")
    if error is None:
        assert warnings(projects_dir) == [] and problems == ()
        assert approve_plan("demo", projects_dir=projects_dir) == ("T01", "T02")
    else:
        [problem] = problems
        assert problem.code == "ui_spec_invalid" and error in problem.message
        assert problem.message.startswith("UI.md has errors: ")
        assert problem.message.endswith(". Fix it, or generate the plan again")
        with pytest.raises(PlanInvalid):
            approve_plan("demo", projects_dir=projects_dir)
        listed = list_tickets("demo", projects_dir=projects_dir).tickets
        assert {ticket.meta.status for ticket in listed} == {"draft"}
    assert run_git(git_repo, "rev-parse", "main") == head


def test_without_a_ui_spec_the_fields_are_cleared(
    plan: Plan, ui_project: Path, tickets: Tickets, projects_dir: Path
) -> None:
    def files() -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (ui_project / "tickets").iterdir()}

    result, _ = plan([item("T01")], ui=None)
    plain = files()
    result, _ = plan([shell("T01", screens=["nope", "nope"])], ui=None)
    assert (result.error, result.attempts, result.fixed) == (None, 1, ())
    assert files() == plain and warnings(projects_dir) == []
    assert set(json.loads((ui_project / PLAN_FILE).read_text("utf-8"))) == {
        "generated_at",
        "understood",
        "tickets",
    }


def test_a_screen_listed_twice_in_a_file_is_an_error() -> None:
    text = "---\nid: T01\ntitle: X\nphase: 0\nstatus: draft\nestimate_h: 2\nscreens: [a, a]\n---\n"
    with pytest.raises(Exception, match="'a' is listed more than once"):
        parse_ticket(text, "T01-x.md")

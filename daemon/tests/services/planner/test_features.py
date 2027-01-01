"""Planning one feature: what it is made from, what it replaces, and when it is refused."""

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PLAN_FILE,
    PlannerError,
    PlanResult,
    add_feature,
    approve_plan,
    edit_feature,
    get_feature,
    is_first_plan,
    list_features,
    plan_overview,
)
from spoolhq.services.projects import init_project, load_project, save_project
from spoolhq.services.projects.model import TemplateInfo
from spoolhq.services.scheduler import NewTicket, create_ticket, edit_ticket
from spoolhq.services.tickets import Ticket, TicketError, list_tickets, load_ticket
from tests.conftest import commit_file, plan_transcript, run_git, set_identity
from tests.repo_plan import (
    commit_plan,
    confirm_now,
    local_settings,
    make_repo_project,
    ticket_text,
    write_local,
)
from tests.services.planner.test_planner import plan, snapshot

BRIEF = "A reader gets a reminder two days before a loan ends.\n\n- It names the book."
TASK = f"# Loan reminders\n\n{BRIEF}"
PRODUCT = "# Library\n\nReaders borrow books.\n\n- A shop sells old books.\n"
DAY = date(2027, 1, 2)


def planned(ticket_id: str, phase: int = 0, **more: Any) -> dict[str, Any]:
    item = {"text": "`remind(1)` returns 2", "check": "diff"}
    return {
        "id": ticket_id,
        "title": f"Planned {ticket_id}",
        "phase": phase,
        "purpose": "Needed.",
        "depends_on": [],
        "estimate_h": 2,
        "review_required": False,
        "scope": ["Do it"],
        "done_when": [item],
        "interface": [],
        **more,
    }


def write(workspace: Path, ticket_id: str, status: str, phase: int = 0, more: str = "") -> None:
    text = (
        f"---\nid: {ticket_id}\ntitle: Old {ticket_id}  # mine\nphase: {phase}\nstatus: {status}\n"
        f"estimate_h: 1\n{more}---\n\nA long body of {ticket_id}.\r\n\n## Done when\n\n- [ ] x\n"
    )
    (workspace / "tickets" / f"{ticket_id}-old.md").write_bytes(text.encode())


@pytest.fixture
def library(git_repo: Path, plan_project: Path) -> Path:
    """``demo``: a described product with code, one finished and one running ticket."""
    set_identity(git_repo)
    commit_file(git_repo, "app.py", "print('hello')\n", "code")
    (plan_project / "CONTEXT.md").write_text(PRODUCT, encoding="utf-8", newline="\n")
    (plan_project / "tickets").mkdir(exist_ok=True)
    write(plan_project, "T01", "done")
    write(plan_project, "T02", "running", 3)
    return plan_project


Go = Callable[..., tuple[PlanResult, FakeRunner]]


@pytest.fixture
def go(projects_dir: Path, home: Path, tmp_path: Path) -> Go:
    """``go(answer…)`` plans F01, or the ``feature`` given, with these answers."""
    count = 0

    def run(*answers: Any, feature: str | None = "F01", spec: str = TASK) -> Any:
        nonlocal count
        files = []
        for answer in answers:
            count += 1
            answer = {"tickets": answer} if isinstance(answer, list) else answer
            files.append(plan_transcript(tmp_path / f"a{count}.jsonl", answer, spec=spec))
        runner = FakeRunner(files)
        return plan(runner, projects_dir, home, feature=feature), runner

    return run


def add(projects_dir: Path, title: str = "Loan reminders", text: str = BRIEF) -> str:
    return add_feature("demo", title, text, projects_dir=projects_dir, today=DAY).id


def tickets(projects_dir: Path) -> dict[str, Ticket]:
    listing = list_tickets("demo", projects_dir=projects_dir)
    assert listing.invalid == []
    return {ticket.id: ticket for ticket in listing.tickets}


def state(projects_dir: Path, feature_id: str = "F01") -> tuple[str, tuple[str, ...]]:
    found = get_feature("demo", feature_id, projects_dir=projects_dir)
    return found.state, found.tickets


def retitle(ticket_id: str, projects_dir: Path) -> None:
    """The user's edit in the app, which can't change the feature."""
    ticket = load_ticket("demo", ticket_id, projects_dir=projects_dir)
    meta = ticket.meta.model_copy(update={"title": "Mine", "feature": None})
    edit_ticket("demo", ticket_id, meta, ticket.body, projects_dir=projects_dir)


# --- a brief -------------------------------------------------------------------------------


def test_add_edit_and_list(library: Path, projects_dir: Path) -> None:
    assert (add(projects_dir), add(projects_dir, "Fines")) == ("F01", "F02")
    path = library / "features/F01-loan-reminders.md"
    head = "---\nid: F01\ntitle: Loan reminders\ncreated: 2027-01-02\n---\n\n"
    assert path.read_bytes() == f"{head}{BRIEF}\n".encode()
    edit_feature("demo", "F01", "Other.\r\nText.", projects_dir=projects_dir)
    assert path.read_bytes() == f"{head}Other.\nText.\n".encode()
    (library / "features/F03-bad.md").write_text("x", encoding="utf-8")
    found = list_features("demo", projects_dir=projects_dir)
    assert [(f.brief.id, f.state, f.tickets) for f in found.features] == [
        ("F01", "draft", ()),
        ("F02", "draft", ()),
    ]
    assert [file.file_name for file in found.invalid] == ["features/F03-bad.md"]
    before = snapshot(library / "features")
    with pytest.raises(TicketError, match="the text must not be empty"):
        edit_feature("demo", "F01", " \n", projects_dir=projects_dir)
    assert snapshot(library / "features") == before


def test_an_approved_brief_stays_as_it_is(library: Path, projects_dir: Path, go: Go) -> None:
    add(projects_dir)
    go([planned("T03")])
    assert approve_plan("demo", projects_dir=projects_dir) == ("T03",)
    assert state(projects_dir) == ("open", ("T03",))
    assert (library / "features/F01-loan-reminders.md").exists()  # the plan is on the machine
    message = "^F01 is approved. Describe the change as a new feature$"
    with pytest.raises(TicketError, match=message):
        edit_feature("demo", "F01", "Other", projects_dir=projects_dir)
    with pytest.raises(PlannerError, match=message):
        go()
    write(library, "T03", "done", more="feature: F01\n")
    (library / "tickets/T03-planned-t03.md").unlink()
    assert state(projects_dir) == ("done", ("T03",))


# --- a plan for it --------------------------------------------------------------------------


def test_a_brief_becomes_drafts_and_nothing_else_changes(
    library: Path, projects_dir: Path, go: Go
) -> None:
    create_ticket(
        "demo", NewTicket(title="By hand", done_when="- [ ] x"), projects_dir=projects_dir
    )
    add(projects_dir)
    before = snapshot(library / "tickets")
    result, runner = go([planned("T04", 2), planned("T05", 4, depends_on=["T04", "T01", "T02"])])
    assert (result.error, result.written) == (None, ("T04", "T05"))
    after = snapshot(library / "tickets")
    assert {name: after[name] for name in before} == before
    found = tickets(projects_dir)
    assert [found[i].meta.feature for i in ("T01", "T03", "T04", "T05")] == [
        None,
        None,
        "F01",
        "F01",
    ]
    assert [found[i].meta.phase for i in ("T04", "T05")] == [4, 6]  # T02's 3 is the highest
    assert state(projects_dir) == ("draft", ("T04", "T05"))

    [(prompt, policy)] = runner.calls
    assert policy.read_only
    assert "- T01 · Old T01 · done\n" in prompt and "A long body of T01" not in prompt
    assert "A long body of T02" in prompt
    spec = prompt.split("\n<spec>\n")[1].split("\n</spec>")[0]
    product = prompt.split("\n<product>\n")[1].split("\n</product>")[0]
    parts = prompt.split("\n<parts>\n")[1].split("\n</parts>")[0]
    assert TASK in spec and "shop" not in spec and "shop" not in parts
    assert "A shop sells old books." in product
    overview = plan_overview("demo", projects_dir=projects_dir)
    assert (overview.feature, overview.problems) == ("F01", ())
    assert all(part.startswith("S") for entry in overview.understood for part in entry.parts)


@pytest.mark.parametrize(("kept", "phases"), [((), [0, 1]), ((2,), [3, 4]), ((0, 5, 1), [6, 7])])
def test_the_phase_comes_after_every_kept_one(
    library: Path, projects_dir: Path, go: Go, kept: tuple[int, ...], phases: list[int]
) -> None:
    for path in (library / "tickets").iterdir():
        path.unlink()
    for number, phase in enumerate(kept, 1):
        write(library, f"T{number:02d}", "done", phase)
    add(projects_dir)
    first, second = f"T{len(kept) + 1:02d}", f"T{len(kept) + 2:02d}"
    answer = [planned(first, 1), planned(second, 2)]
    for _ in range(2):  # planning again doesn't count its own drafts
        assert go(answer)[0].error is None
        found = tickets(projects_dir)
        assert [found[i].meta.phase for i in (first, second)] == phases


def test_planning_again_replaces_only_its_own_unedited_drafts(
    library: Path, projects_dir: Path, go: Go
) -> None:
    add(projects_dir)
    go([planned("T03"), planned("T04"), planned("T05")])
    retitle("T04", projects_dir)
    assert tickets(projects_dir)["T04"].meta.feature == "F01"
    before = snapshot(library / "tickets")
    result, _ = go([planned("T03", title="Other")])
    assert (result.written, result.deleted) == (("T03",), ("T05",))
    assert set(result.kept) == {"T01", "T02", "T04"}
    after = snapshot(library / "tickets")
    kept = [name for name in before if name[:3] in ("T01", "T02", "T04")]
    assert len(kept) == 3 and all(after[name] == before[name] for name in kept)
    assert tickets(projects_dir)["T03"].meta.title == "Other"


def test_what_the_model_says_about_the_feature_is_ignored(
    library: Path, projects_dir: Path, go: Go
) -> None:
    add(projects_dir)
    result, _ = go([planned("T03", feature="F99"), planned("T04", feature={"x": 1})])
    assert (result.error, result.attempts) == (None, 1)
    assert {tickets(projects_dir)[i].meta.feature for i in ("T03", "T04")} == {"F01"}


def test_an_id_that_exists_and_a_part_of_the_product_are_asked_again(
    library: Path, projects_dir: Path, go: Go
) -> None:
    add(projects_dir)
    _, runner = go([planned("T01")], [planned("T03")])
    assert "T01" in runner.calls[1][0].split("previous answer was invalid")[1][:400]
    assert tickets(projects_dir)["T01"].meta.title == "Old T01"
    shop = plan_answer(part="S3")  # the brief has two parts, so this is one of CONTEXT.md
    _, runner = go(shop, [planned("T03")])
    assert "S3" in runner.calls[1][0].split("previous answer")[1][:800]


def plan_answer(part: str) -> dict[str, Any]:
    entry = {"text": "Old books are sold.", "kind": "stated", "parts": [part]}
    return {"tickets": [planned("T03")], "understood": [entry] * 3}


def test_every_part_of_the_brief_is_answered(library: Path, projects_dir: Path, go: Go) -> None:
    add(projects_dir)
    gap = {"tickets": [planned("T03")], "coverage": [{"part": "S1", "items": ["T03.1"]}]}
    result, runner = go(gap, [planned("T03")])
    assert (result.error, result.attempts) == (None, 2)
    assert "S2" in runner.calls[1][0].split("previous answer")[1][:800]


# --- refused, and no agent started ----------------------------------------------------------


def refused(go: Go, feature: str | None = "F01") -> str:
    """The reason; an agent would end the test, for it has no answer to give."""
    with pytest.raises(PlannerError) as error:
        go(feature=feature)
    return str(error.value)


def test_one_plan_waits_at_a_time(library: Path, projects_dir: Path, go: Go) -> None:
    add(projects_dir)
    add(projects_dir, "Fines")
    go([planned("T03")])
    waiting = "Approve or discard the drafts of F01 first"
    assert refused(go, "F02") == waiting == refused(go, None)
    retitle("T03", projects_dir)
    assert refused(go, "F02") == waiting
    (library / "tickets/T03-planned-t03.md").unlink()
    result, _ = go([planned("T03")], feature=None, spec=PRODUCT)
    assert result.error is None
    assert refused(go) == "Approve or discard the drafts of the plan first"
    assert tickets(projects_dir)["T03"].meta.feature is None


def test_what_the_project_lacks(library: Path, projects_dir: Path, go: Go) -> None:
    assert refused(go) == "no feature F01 in project 'demo'"
    add(projects_dir)
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = None
    save_project(settings, projects_dir=projects_dir)
    # It has code already.
    assert refused(go) == "This project has no test command yet. Set it in Settings"
    (library / "CONTEXT.md").unlink()
    assert refused(go) == "Describe the project first: one sentence in CONTEXT.md is enough"


def test_a_project_without_tickets_and_code_gets_its_first_plan(
    plan_project: Path, projects_dir: Path, go: Go
) -> None:
    add(projects_dir)
    assert refused(go) == "Generate the first plan from CONTEXT.md"


def first_plan(projects_dir: Path, *, described: bool = False) -> bool:
    settings = load_project("demo", projects_dir=projects_dir)
    found = list_tickets("demo", projects_dir=projects_dir).tickets
    return is_first_plan(settings, found, described)


def test_the_first_plan_of_an_empty_project(
    git_repo: Path, plan_project: Path, projects_dir: Path
) -> None:
    (plan_project / "tickets").mkdir(exist_ok=True)
    assert first_plan(projects_dir)
    write(plan_project, "T01", "draft")
    assert first_plan(projects_dir)  # until it is approved it can be made again
    for status in ("ready", "running", "done"):
        write(plan_project, "T01", status)
        assert not first_plan(projects_dir)
    write(plan_project, "T01", "draft")
    set_identity(git_repo)
    commit_file(git_repo, "app.py", "print('hello')\n", "code")
    assert not first_plan(projects_dir)  # it was there before SpoolHQ, described or not
    assert not first_plan(projects_dir, described=True)


def test_the_code_of_a_template_is_no_work_of_the_user(library: Path, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.template = TemplateInfo(name="fixture", source="fixture")
    save_project(settings, projects_dir=projects_dir)
    assert not first_plan(projects_dir)
    for ticket in ("T01", "T02"):
        (library / "tickets" / f"{ticket}-old.md").unlink()
    assert first_plan(projects_dir)
    assert not first_plan(projects_dir, described=True)


@pytest.mark.integration
def test_a_clone_of_a_shared_project_needs_no_first_plan(
    git_repo: Path, projects_dir: Path, tmp_path: Path
) -> None:
    make_repo_project(git_repo, projects_dir, {"project.yaml": "commands: {test: just test}\n"})
    confirm_now(projects_dir)
    assert first_plan(projects_dir)  # SpoolHQ's own files are no code
    commit_plan(git_repo, {"tickets/T01-greet-t01.md": ticket_text("T01"), "CONTEXT.md": PRODUCT})
    assert not first_plan(projects_dir)
    clone, elsewhere = tmp_path / "clone", tmp_path / "elsewhere"
    run_git(tmp_path, "clone", "--quiet", str(git_repo), str(clone))
    workspace = init_project("demo", clone, projects_dir=elsewhere).path
    write_local(workspace, local_settings(clone))
    assert not first_plan(elsewhere)


@pytest.mark.integration
def test_an_unconfirmed_description(git_repo: Path, projects_dir: Path, go: Go) -> None:
    workspace = make_repo_project(
        git_repo, projects_dir, {"project.yaml": "commands: {test: just test}\n"}
    )
    commit_file(git_repo, "app.py", "print('hello')\n", "code")
    confirm_now(projects_dir)
    add(projects_dir)
    assert refused(go).startswith("Describe the project first")
    (workspace / "CONTEXT.md").write_text(PRODUCT, encoding="utf-8")
    assert refused(go) == "Confirm CONTEXT.md first"
    (workspace / "CONTEXT.md").unlink()
    commit_plan(git_repo, {"CONTEXT.md": PRODUCT})
    assert go([planned("T01")])[0].error is None


def test_a_damaged_brief_or_ticket(library: Path, projects_dir: Path, go: Go) -> None:
    add(projects_dir)
    (library / "features/F01-loan-reminders.md").write_bytes(b"\xff")
    assert "not UTF-8 text" in refused(go)
    (library / "features/F01-loan-reminders.md").unlink()
    add(projects_dir)
    (library / "tickets/T09-x.md").write_text("x", encoding="utf-8")
    assert refused(go).startswith("some ticket files are invalid")


# --- approving ------------------------------------------------------------------------------


def test_a_brief_that_changed_since_its_plan_stops_the_approval(
    library: Path, projects_dir: Path, go: Go
) -> None:
    add(projects_dir)
    go([planned("T03")])
    edit_feature("demo", "F01", "Something else.", projects_dir=projects_dir)
    before = snapshot(library / "tickets")
    message = "F01 changed since its plan was made. Plan it again"
    [problem] = plan_overview("demo", projects_dir=projects_dir).problems
    assert (problem.code, problem.ticket_ids, problem.message) == (
        "feature_changed",
        ("T03",),
        message,
    )
    with pytest.raises(PlannerError, match=message):
        approve_plan("demo", projects_dir=projects_dir)
    assert snapshot(library / "tickets") == before
    edit_feature("demo", "F01", BRIEF, projects_dir=projects_dir)
    assert plan_overview("demo", projects_dir=projects_dir).problems == ()

    (library / PLAN_FILE).unlink()  # nobody knows what the plan was made from
    assert message in str(plan_overview("demo", projects_dir=projects_dir).problems)
    (library / "features/F01-loan-reminders.md").unlink()
    assert "The brief of F01 is gone" in str(
        plan_overview("demo", projects_dir=projects_dir).problems
    )


def test_the_plan_records_its_feature(library: Path, projects_dir: Path, go: Go) -> None:
    add(projects_dir)
    go([planned("T03")])
    record = json.loads((library / PLAN_FILE).read_text(encoding="utf-8"))
    brief = get_feature("demo", "F01", projects_dir=projects_dir).brief
    assert record["feature"] == {"id": "F01", "brief": brief.digest}
    assert load_ticket("demo", "T03", projects_dir=projects_dir).meta.feature == "F01"

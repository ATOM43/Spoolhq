"""A bug from its report to the approval: no design run, its own images, and the approved screens
as names only."""

import json
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PlannerError,
    add_feature,
    approve_plan,
    discard_feature,
    edit_feature,
    feature_detail,
    get_feature,
)
from spoolhq.services.planner.ui_changes import in_work
from spoolhq.services.projects import context_state, load_project, save_project
from spoolhq.services.runloop import RunLoopError, feature_status, ticket_ui
from spoolhq.services.runloop.pages import due_ui
from spoolhq.services.runs import RunStatus
from spoolhq.services.tickets import Report
from tests.conftest import GITHUB_URL, make_github_remote, run_git
from tests.repo_plan import local_settings, snapshot, write_local
from tests.services.runloop.test_feature_ui import (
    ANSWER,
    DAY,
    Library,
    add_image,
    in_repository,  # noqa: F401 - a fixture
    library,  # noqa: F401 - a fixture
    planned,
)

REPORT = Report("The card was not found.", "`find('0042')` returns Ada.", "Search 0042.")
TASK = f"# Bug: Lost card\n\n{REPORT.text}"


def add_bug(found: Library, title: str = "Lost card") -> str:
    return add_feature(
        "demo", title, REPORT.text, kind="bug", projects_dir=found.projects, today=DAY
    ).id


def answer(*tickets: dict[str, Any], expected: list[str] | None = None) -> dict[str, Any]:
    first = expected if expected is not None else [f"{tickets[0]['id']}.1"]
    coverage = [
        {"part": "S1", "items": [], "why": "context"},
        {"part": "S2", "items": first},
        {"part": "S3", "items": [], "why": "context"},
    ]
    return {"tickets": list(tickets), "coverage": coverage}


def plan(found: Library, *answers: Any, bug: str = "B01") -> tuple[FakeRunner, Any]:
    return found.plan(*answers, tickets=[], feature=bug, spec=TASK)


def set_ui_spec(found: Library, on: bool) -> None:
    settings = load_project("demo", projects_dir=found.projects)
    settings.context.ui_spec = on
    save_project(settings, projects_dir=found.projects)


def test_from_the_report_to_the_approval(library: Library) -> None:  # noqa: F811
    assert add_bug(library) == "B01"
    (library.workspace / "UI.md").write_bytes(b"Mine.\r\n")
    spec, context = library.spec_files(), (library.workspace / "CONTEXT.md").read_bytes()

    runner, run = plan(library, answer(planned("T03", "readers", "loans", ui_shell=True)))

    assert run.status is RunStatus.DONE, run.reason
    [(prompt, policy)] = runner.calls  # no design run
    events = library.registry.get("demo").run_log.events_since(0, run.id)
    assert any(e.payload.get("reused") == "a bug keeps the design" for e in events)
    assert policy.images == () and "reference images" not in prompt
    assert "Readers borrow books." in prompt.split("\n<product>\n")[1]
    screens = prompt.split("\n<screens>\n")[1].split("\n</screens>")[0]
    assert "- " not in screens and "loans · /loans · A table of loans" in screens
    assert "readers · /readers\n" in screens and "An overdue loan gets" not in prompt
    ticket = library.tickets()["T03"]
    assert (ticket.meta.feature, ticket.meta.screens) == ("B01", ["readers", "loans"])
    assert not ticket.meta.ui_shell
    overview = library.overview()
    assert (overview.feature, overview.problems) == ("B01", ())
    codes = {warning.code for warning in overview.warnings}
    assert not codes & {"ui_spec", "uncovered_screens", "ui_shell", "uncovered_part"}
    assert overview.ui_commit is None

    head = run_git(library.repo, "rev-parse", "main")
    library.approve()
    assert run_git(library.repo, "rev-parse", "main") == head
    assert library.spec_files() == spec
    assert (library.workspace / "UI.md").read_bytes() == b"Mine.\r\n"
    assert (library.workspace / "CONTEXT.md").read_bytes() == context
    with pytest.raises(Exception, match="B01 is approved. Report it again as a new bug"):
        edit_feature("demo", "B01", title="x", projects_dir=library.projects)
    with pytest.raises(RunLoopError, match="B01 is approved. Report it again as a new bug"):
        plan(library)


def test_its_screens_reach_the_agents_and_are_nobodys_work(library: Library) -> None:  # noqa: F811
    add_bug(library)
    plan(library, answer(planned("T03", "loans")))
    library.approve()
    ticket = library.tickets()["T03"]
    settings = load_project("demo", projects_dir=library.projects)
    view, missing = ticket_ui(settings, library.projects, ticket)
    assert view is not None and missing == ()
    assert [file for file, _ in view.screens] == ["docs/ui/screens/loans.md"]
    assert in_work([ticket]).screens == {}  # a feature may change the screen meanwhile
    before = due_ui(settings, library.projects)
    path = library.workspace / "tickets/T03-planned-t03.md"
    path.write_text(path.read_text("utf-8").replace("status: ready", "status: done"), "utf-8")
    assert due_ui(settings, library.projects) == before  # the screen isn't built by it
    _, run = library.plan(ANSWER, tickets=[planned("T04", "readers", "fines")])
    assert run.status is RunStatus.DONE, run.reason


def test_a_screen_that_only_a_bugs_ticket_names_is_still_uncovered(library: Library) -> None:  # noqa: F811
    add_bug(library)
    plan(library, answer(planned("T03", "readers")))
    library.approve()
    gap = {"tickets": [planned("T04", "fines")]}
    runner, run = library.plan(ANSWER, gap, {"tickets": [planned("T04", "fines")]}, tickets=[])
    assert run.status is RunStatus.DONE, run.reason
    assert "no ticket names 'readers'" in runner.calls[2][0]
    assert "No ticket builds: readers" in [w.message for w in library.overview().warnings]


def test_an_unknown_screen_and_a_second_ticket(library: Library) -> None:  # noqa: F811
    add_bug(library)
    runner, run = plan(
        library,
        answer(planned("T03", "nowhere")),
        answer(planned("T03"), planned("T04")),  # two causes are the model's to judge
    )
    assert run.status is RunStatus.DONE, run.reason
    assert "unknown screen 'nowhere'" in runner.calls[1][0]
    assert {"T03", "T04"} <= {*library.tickets()}


def test_the_expectation_has_to_be_a_first_item(library: Library) -> None:  # noqa: F811
    add_bug(library)
    two = planned("T03")
    two["done_when"] = [*two["done_when"], {"text": "A test finds 42", "check": "diff"}]
    second = answer(two, expected=["T03.2"])
    runner, run = plan(library, second, second)
    assert run.status is RunStatus.DONE, run.reason
    why = "S2 says what should happen, so a ticket's first item has to cover it"
    assert why in runner.calls[1][0]
    assert [w.message for w in library.overview().warnings if w.code == "uncovered_part"]
    none = answer(planned("T03"))
    none["coverage"][1] = {"part": "S2", "items": [], "why": "context"}
    runner, _ = plan(library, none, answer(planned("T03")))
    assert why in runner.calls[1][0]
    assert not [w for w in library.overview().warnings if w.code == "uncovered_part"]


@pytest.mark.parametrize("ui_spec", [True, False])
def test_only_its_own_images_are_sent(library: Library, ui_spec: bool) -> None:  # noqa: F811
    add_bug(library)
    mine = [add_image(library, name) for name in ("B01-a.png", "B01-list.jpg.png")]
    for name in ("B02-a.png", "B010-a.png", "F01-a.png", "list.png", "B01.png"):
        add_image(library, name)
    about = {"B01-a.png": {"note": "The empty list", "view": "current"}}
    (library.workspace / ".spoolhq/ui-images.json").write_text(json.dumps(about), "utf-8")
    set_ui_spec(library, ui_spec)
    runner, run = plan(library, answer(planned("T03", "loans")))
    assert run.status is RunStatus.DONE, run.reason
    [(prompt, policy)] = runner.calls
    assert [p.relative_to(library.repo).as_posix() for p in policy.images] == mine
    assert policy.read_only
    notes = prompt.split("\n<image_notes>\n")[1].split("\n</image_notes>")[0]
    assert f'{{"file": "{mine[0]}", "note": "The empty list", "view": "current"}}' in notes
    assert ("<screens>" in prompt) is ui_spec
    assert library.tickets()["T03"].meta.screens == (["loans"] if ui_spec else [])


def test_no_design_run_gets_a_bugs_image(library: Library) -> None:  # noqa: F811
    other = add_image(library, "B01-a.png")
    runner, _ = library.plan("Nothing.", "Nothing.", tickets=[])
    assert other not in runner.calls[0][0]
    assert all(path.name != "B01-a.png" for path in runner.calls[0][1].images)


def test_too_many_images_are_refused_before_an_agent_starts(library: Library) -> None:  # noqa: F811
    add_bug(library)
    for number in range(21):
        add_image(library, f"B01-{number}.png")
    status = feature_status("demo", "B01", projects_dir=library.projects, home=library.home)
    assert status.plan_blocked == "reference images: 21 files, at most 20"


def test_one_plan_waits_at_a_time(library: Library) -> None:  # noqa: F811
    add_bug(library)
    plan(library, answer(planned("T03")))
    with pytest.raises(RunLoopError, match="Approve or discard the drafts of B01 first"):
        library.plan(ANSWER)
    (library.workspace / "UI.md").write_bytes(b"Mine.\n")
    before = snapshot(library.workspace)
    gone = discard_feature("demo", "B01", [], projects_dir=library.projects)
    after = snapshot(library.workspace)
    assert gone.tickets == ("T03",)
    names = ("bugs/B01-lost-card.md", "tickets/T03-planned-t03.md", ".spoolhq/plan.json")
    left = {str(library.workspace / name) for name in names}
    assert {path for path in before if path not in after} == left
    assert after == {path: data for path, data in before.items() if path not in left}
    (library.workspace / "UI.md").unlink()
    assert library.plan(ANSWER)[1].status is RunStatus.DONE
    add_bug(library)
    with pytest.raises(RunLoopError, match="Approve or discard the drafts of F01 first"):
        plan(library)


@pytest.mark.parametrize("remote", [False, True])
def test_approving_in_the_repository_is_one_commit(
    in_repository: Library,  # noqa: F811
    tmp_path: Path,
    remote: bool,
) -> None:
    found = in_repository
    bare = make_github_remote(found.repo, tmp_path / "remote.git") if remote else None
    if remote:
        write_local(found.workspace, local_settings(found.repo, git={"remote": GITHUB_URL}))
    add_bug(found)
    source = (found.workspace / "bugs/B01-lost-card.md").read_bytes()
    _, run = plan(found, answer(planned("T02", "loans")))
    assert run.status is RunStatus.DONE, run.reason
    before = run_git(found.repo, "rev-parse", "main").strip()
    found.approve()
    log = run_git(found.repo, "log", "--format=%s", "--name-only", f"{before}..main")
    assert log.split("\n\n") == [
        "docs: approve T02 for B01",
        ".spoolhq/bugs/B01-lost-card.md\n.spoolhq/tickets/T02-planned-t02.md\n",
    ]
    committed = run_git(found.repo, "show", "main:.spoolhq/bugs/B01-lost-card.md")
    assert committed.encode() == source
    assert not (found.workspace / "bugs/B01-lost-card.md").exists()
    assert get_feature("demo", "B01", projects_dir=found.projects).brief.committed
    if bare is not None:
        assert run_git(bare, "rev-parse", "main") == run_git(found.repo, "rev-parse", "main")


@pytest.mark.parametrize("state", ["missing", "unconfirmed"])
def test_no_description_is_needed_and_none_is_committed(
    in_repository: Library,  # noqa: F811
    state: str,
) -> None:
    found = in_repository
    run_git(found.repo, "rm", "--quiet", ".spoolhq/CONTEXT.md")
    run_git(found.repo, "commit", "--quiet", "--no-verify", "-m", "no spec")
    context = found.workspace / "CONTEXT.md"
    context.unlink(missing_ok=True)
    if state == "unconfirmed":
        context.write_bytes(b"# Library\r\n\r\nA shop sells old books.\r\n")
    there = context.read_bytes() if context.exists() else None
    assert context_state("demo", projects_dir=found.projects) == state
    add_bug(found)
    runner, run = plan(found, answer(planned("T02")))
    assert run.status is RunStatus.DONE, run.reason
    assert "The project has no description" in runner.calls[0][0]
    assert "<product>" not in runner.calls[0][0] and "old books" not in runner.calls[0][0]
    found.approve()
    assert (context.read_bytes() if context.exists() else None) == there
    assert "CONTEXT.md" not in run_git(found.repo, "ls-tree", "-r", "--name-only", "main")
    with pytest.raises(RunLoopError, match="CONTEXT.md"):  # a feature still needs one
        found.plan(ANSWER)


def test_what_is_unknown_or_gone(library: Library) -> None:  # noqa: F811
    with pytest.raises(RunLoopError, match="no bug B01 in project 'demo'") as unknown:
        plan(library)
    assert type(unknown.value).__name__ == "NotFoundError"
    add_bug(library)
    plan(library, answer(planned("T03")))
    (library.workspace / "bugs/B01-lost-card.md").unlink()
    found = feature_detail("demo", "B01", projects_dir=library.projects)
    assert (found.errors, found.tickets) == (("The brief of B01 is gone",), ("T03",))
    with pytest.raises(PlannerError, match="The brief of B01 is gone"):
        approve_plan("demo", projects_dir=library.projects)

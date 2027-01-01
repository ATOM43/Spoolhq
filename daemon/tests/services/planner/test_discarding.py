"""Discarding a feature: what goes, what stays, and when nothing changes."""

import threading
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PLAN_FILE,
    PlannerError,
    approve_plan,
    check_discardable,
    discard_feature,
    edit_feature,
    feature_detail,
    generate_plan,
    list_features,
)
from spoolhq.services.projects import EditConflict, open_plan
from spoolhq.services.tickets import TicketError, TicketValidationError, find_brief, list_tickets
from tests.conftest import answered, commit_file, plan_transcript, run_git
from tests.repo_plan import (
    commit_plan,
    confirm_now,
    make_repo_project,
    snapshot,
    ticket_text,
)
from tests.services.planner.test_features import (
    PRODUCT,
    TASK,
    Go,
    add,
    go,  # noqa: F401 - a fixture
    library,  # noqa: F401 - a fixture
    planned,
    retitle,
    write,
)

FEATURE = "feature: F01\n"


def discard(projects_dir: Path, *edited: str, feature: str = "F01") -> tuple[Any, Any]:
    gone = discard_feature("demo", feature, edited, projects_dir=projects_dir)
    return gone.tickets, gone.edited


def refused(projects_dir: Path, folder: Path, *edited: str) -> str:
    """The reason, the same as the check's; nothing changed."""
    before = snapshot(folder)
    with pytest.raises(TicketError) as error:
        discard(projects_dir, *edited)
    assert snapshot(folder) == before
    with pytest.raises(TicketError) as check:
        check_discardable("demo", "F01", projects_dir=projects_dir)
    assert str(check.value) == str(error.value)
    return str(error.value)


@pytest.mark.parametrize("edited", [(), ("T04",), ("T03", "T04", "T05")])
def test_everything_of_the_feature_goes_and_nothing_else(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
    edited: tuple[str, ...],
) -> None:
    before = snapshot(library)
    add(projects_dir)
    go([planned("T03"), planned("T04"), planned("T05")])
    for ticket_id in edited:
        retitle(ticket_id, projects_dir)
    detail = feature_detail("demo", "F01", projects_dir=projects_dir)
    assert (detail.tickets, detail.drafts.edited) == (("T03", "T04", "T05"), edited)
    assert discard(projects_dir, *reversed(edited)) == (("T03", "T04", "T05"), edited)
    assert snapshot(library) == before
    with pytest.raises(TicketError, match="^no feature F01 in project 'demo'$"):
        discard(projects_dir)


def test_without_drafts_the_other_plan_stays(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
) -> None:
    go([planned("T03")], feature=None, spec=PRODUCT)
    before = snapshot(library)
    add(projects_dir)
    assert discard(projects_dir) == ((), ())
    assert snapshot(library) == before and str(library / PLAN_FILE) in before


def test_without_a_plan_file_every_draft_counts_as_edited(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
) -> None:
    add(projects_dir)
    go([planned("T03")])
    (library / PLAN_FILE).unlink()
    before = snapshot(library)
    with pytest.raises(TicketError, match="^The drafts of F01 changed. Look at them again$"):
        discard(projects_dir)
    assert snapshot(library) == before
    assert discard(projects_dir, "T03") == (("T03",), ("T03",))


def test_then_another_feature_and_the_whole_product_can_be_planned(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
) -> None:
    add(projects_dir)
    add(projects_dir, "Fines")
    go([planned("T03")])
    with pytest.raises(PlannerError, match="Approve or discard the drafts of F01 first"):
        go(feature="F02")
    discard(projects_dir)
    fines = TASK.replace("Loan reminders", "Fines")
    assert go([planned("T03")], feature="F02", spec=fines)[0].error is None
    discard(projects_dir, feature="F02")
    assert go([planned("T03")], feature=None, spec=PRODUCT)[0].error is None


@pytest.mark.parametrize("edited", [(), ("T03", "T04")])
def test_an_old_list_of_edited_drafts_changes_nothing(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
    edited: tuple[str, ...],
) -> None:
    add(projects_dir)
    go([planned("T03"), planned("T04")])
    retitle("T03", projects_dir)
    before = snapshot(library)
    with pytest.raises(TicketError, match="^The drafts of F01 changed. Look at them again$"):
        discard(projects_dir, *edited)
    assert snapshot(library) == before


@pytest.mark.parametrize(
    "statuses", [("ready", "draft"), ("blocked", "draft"), ("done", "draft"), ("done", "done")]
)
def test_an_approved_feature_stays(
    library: Path,  # noqa: F811
    projects_dir: Path,
    statuses: tuple[str, str],
) -> None:
    add(projects_dir)
    for ticket_id, status in zip(("T03", "T04"), statuses, strict=True):
        write(library, ticket_id, status, more=FEATURE)
    assert refused(projects_dir, library) == "F01 is approved and can't be discarded"


def test_a_ticket_of_something_else_needs_a_draft(
    library: Path,  # noqa: F811
    projects_dir: Path,
) -> None:
    add(projects_dir)
    write(library, "T33", "draft", more=FEATURE)
    write(library, "T34", "draft", more=FEATURE + "depends_on: [T33]\n")
    write(library, "T40", "draft", more="depends_on: [T34, T01]\n")
    message = "T40 depends on T34, which belongs to F01. Change T40 first"
    assert refused(projects_dir, library) == message
    write(library, "T100", "ready", more="depends_on: [T34, T33]\n")
    assert refused(projects_dir, library) == (
        "T40 depends on T34; T100 depends on T33 and T34, which belong to F01. "
        "Change T40 and T100 first"
    )


def test_a_ticket_file_that_cannot_be_read(
    library: Path,  # noqa: F811
    projects_dir: Path,
) -> None:
    add(projects_dir)
    (library / "tickets/T09-x.md").write_bytes(b"\xff")
    message = "tickets/T09-x.md can't be read and may belong to F01. Fix or remove it first"
    assert refused(projects_dir, library) == message


def test_work_that_forbids_it_and_an_unknown_feature(
    library: Path,  # noqa: F811
    projects_dir: Path,
) -> None:
    def busy() -> None:
        raise TicketError("Cancel planning first")

    add(projects_dir)
    before = snapshot(library)
    with pytest.raises(TicketError, match="^Cancel planning first$"):
        discard_feature("demo", "F01", [], projects_dir=projects_dir, check=busy)
    with pytest.raises(TicketError, match="^no feature F09 in project 'demo'$"):
        discard_feature("demo", "F09", [], projects_dir=projects_dir, check=busy)
    assert snapshot(library) == before


# --- all or nothing -------------------------------------------------------------------------


def files_of_f01(library: Path) -> list[Path]:  # noqa: F811
    return [
        library / "features/F01-loan-reminders.md",
        library / "tickets/T03-planned-t03.md",
        library / "tickets/T04-planned-t04.md",
        library / PLAN_FILE,
    ]


@pytest.mark.parametrize("step", range(4))
def test_a_failure_while_removing_puts_everything_back(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    step: int,
) -> None:
    add(projects_dir)
    go([planned("T03"), planned("T04")])
    before, broken, real = snapshot(library), files_of_f01(library)[step], Path.replace

    def replace(path: Path, target: Path) -> Path:
        if path == broken:
            raise PermissionError("in use")
        return real(path, target)

    with monkeypatch.context() as patch:
        patch.setattr(type(broken), "replace", replace)
        with pytest.raises(TicketError, match="^cannot discard F01; nothing changed: in use$"):
            discard(projects_dir)
    assert snapshot(library) == before
    assert discard(projects_dir) == (("T03", "T04"), ())


@pytest.mark.parametrize("step", range(4))
def test_a_backup_that_stays_does_not_undo_it(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    step: int,
) -> None:
    add(projects_dir)
    go([planned("T03"), planned("T04")])
    files, real = files_of_f01(library), Path.unlink
    stuck = files[step].with_name(f".{files[step].name}.plan-bak")

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path == stuck:
            raise PermissionError("in use")
        real(path, missing_ok=missing_ok)

    with monkeypatch.context() as patch:
        patch.setattr(type(stuck), "unlink", unlink)
        assert discard(projects_dir) == (("T03", "T04"), ())
    assert not any(path.exists() for path in files)
    assert list_features("demo", projects_dir=projects_dir).features == []
    assert list_tickets("demo", projects_dir=projects_dir).invalid == []


# --- links ----------------------------------------------------------------------------------


@pytest.mark.parametrize("linked", ["features", "features/F01-loan-reminders.md", "tickets"])
def test_a_link_is_not_followed(
    library: Path,  # noqa: F811
    projects_dir: Path,
    tmp_path: Path,
    linked: str,
) -> None:
    add(projects_dir)
    write(library, "T03", "draft", more=FEATURE)
    path, outside = library / linked, tmp_path / "outside"
    path.rename(outside)
    try:
        path.symlink_to(outside, target_is_directory=outside.is_dir())
    except OSError:
        pytest.skip("links need extra rights here")
    kept = snapshot(tmp_path)
    message = f"{linked} is a link, which SpoolHQ doesn't follow. Remove it first"
    assert refused(projects_dir, library) == message
    assert snapshot(tmp_path) == kept


# --- briefs that can't be read --------------------------------------------------------------


def test_a_damaged_brief_goes_by_its_id(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
) -> None:
    before = snapshot(library)
    add(projects_dir)
    go([planned("T03"), planned("T04")])
    retitle("T04", projects_dir)
    (library / "features/F01-loan-reminders.md").write_bytes(b"---\n\xff")
    detail = feature_detail("demo", "F01", projects_dir=projects_dir)
    assert (detail.brief, detail.approved, detail.drafts.edited) == (None, False, ("T04",))
    assert "not UTF-8 text" in detail.errors[0]
    assert discard(projects_dir, "T04") == (("T03", "T04"), ("T04",))
    assert snapshot(library) == before


def test_two_files_with_one_id_go_together(
    library: Path,  # noqa: F811
    projects_dir: Path,
) -> None:
    add(projects_dir)
    first = library / "features/F01-loan-reminders.md"
    (library / "features/F01-other.md").write_bytes(first.read_bytes())
    (library / "features/F1-x.md").write_text("x", encoding="utf-8")
    (library / "features/notes.md").write_text("x", encoding="utf-8")
    drafts = feature_detail("demo", "F01", projects_dir=projects_dir).drafts
    assert drafts.briefs == ("features/F01-loan-reminders.md", "features/F01-other.md")
    discard(projects_dir)
    assert sorted(path.name for path in (library / "features").iterdir()) == ["F1-x.md", "notes.md"]


def test_a_key_of_a_brief_cannot_change_the_terminal(
    library: Path,  # noqa: F811
    projects_dir: Path,
) -> None:
    add(projects_dir)
    path = library / "features/F01-loan-reminders.md"
    text = path.read_text(encoding="utf-8").replace("created:", '"\\e[2J": 1\ncreated:', 1)
    path.write_text(text, encoding="utf-8", newline="\n")
    [error] = feature_detail("demo", "F01", projects_dir=projects_dir).errors
    assert "unknown key" in error and "\x1b" not in error


@pytest.mark.parametrize("statuses", [("draft", "draft"), ("draft", "ready")])
def test_a_feature_whose_brief_is_gone(
    library: Path,  # noqa: F811
    projects_dir: Path,
    go: Go,  # noqa: F811
    statuses: tuple[str, str],
) -> None:
    before = snapshot(library)
    add(projects_dir)
    (library / "features/F01-loan-reminders.md").unlink()
    for ticket_id, status in zip(("T03", "T04"), statuses, strict=True):
        write(library, ticket_id, status, more=FEATURE)
    gone = "The brief of F01 is gone"
    state = "open" if "ready" in statuses else "draft"
    found = list_features("demo", projects_dir=projects_dir)
    assert (found.features, found.invalid) == ([], [])
    assert [(f.id, f.state, f.tickets, f.error) for f in found.gone] == [
        ("F01", state, ("T03", "T04"), gone)
    ]
    detail = feature_detail("demo", "F01", projects_dir=projects_dir)
    assert (detail.brief, detail.errors, detail.state) == (None, (gone,), state)
    with pytest.raises(TicketError, match=f"^{gone}$"):
        edit_feature("demo", "F01", "x", projects_dir=projects_dir)
    with pytest.raises(PlannerError, match=f"^{gone}$"):
        go()
    with pytest.raises(PlannerError, match=gone):
        approve_plan("demo", projects_dir=projects_dir)
    if state == "open":
        assert refused(projects_dir, library) == "F01 is approved and can't be discarded"
        return
    with pytest.raises(TicketError, match="^The drafts of F01 changed"):
        discard(projects_dir)
    assert discard(projects_dir, "T03", "T04")[0] == ("T03", "T04")
    assert snapshot(library) == before


BRIEF = "---\nid: F01\ntitle: {}\ncreated: 2027-01-02\n---\n\nRemind them.\n"


@pytest.fixture
def shared(git_repo: Path, projects_dir: Path) -> Path:
    """``demo`` with its plan in the repository, which has another F01 with an approved T01."""
    files = {
        "project.yaml": "commands: {test: just test}\n",
        "CONTEXT.md": PRODUCT,
        "features/F01-theirs.md": BRIEF.format("Theirs"),
        "tickets/T01-theirs.md": ticket_text("T01", extra=FEATURE),
        "tickets/T02-theirs.md": ticket_text("T02", extra=FEATURE, depends="T01"),
    }
    workspace = make_repo_project(git_repo, projects_dir, files)
    commit_file(git_repo, "app.py", "print('hello')\n", "code")
    confirm_now(projects_dir)
    for folder in ("features", "tickets"):
        (workspace / folder).mkdir(exist_ok=True)
    return workspace


@pytest.mark.integration
def test_beside_another_brief_of_the_repository_only_the_drafts_here_go(
    shared: Path, projects_dir: Path, git_repo: Path
) -> None:
    before = snapshot(shared)
    (shared / "features/F01-mine.md").write_bytes(BRIEF.format("Mine").encode())
    write(shared, "T01", "draft", more=FEATURE)  # their T01 has the number too
    write(shared, "T03", "draft", more=FEATURE)
    head = run_git(git_repo, "rev-parse", "HEAD")
    repo = snapshot(git_repo)

    detail = feature_detail("demo", "F01", projects_dir=projects_dir)
    assert detail.brief is not None and detail.brief.title == "Theirs"
    assert "This draft can be discarded" in detail.errors[0]
    assert discard(projects_dir, "T01", "T03") == (("T01", "T03"), ("T01", "T03"))
    assert snapshot(shared) == before and snapshot(git_repo) == repo
    assert run_git(git_repo, "rev-parse", "HEAD") == head
    found = list_tickets("demo", projects_dir=projects_dir)
    assert ([t.id for t in found.tickets], found.invalid) == (["T01", "T02"], [])
    # Now there is only theirs.
    assert refused(projects_dir, shared) == "F01 is approved and can't be discarded"


@pytest.mark.integration
def test_a_brief_in_the_repository_without_tickets_stays(
    shared: Path, projects_dir: Path, git_repo: Path
) -> None:
    gone = {"tickets/T01-theirs.md": None, "tickets/T02-theirs.md": None}
    commit_plan(git_repo, gone)
    message = "F01 is approved and can't be discarded"
    assert refused(projects_dir, shared) == message
    # Left from its approval: the same text, with Windows' line endings.
    left = BRIEF.format("Theirs").replace("\n", "\r\n").encode()
    (shared / "features/F01-theirs.md").write_bytes(left)
    assert refused(projects_dir, shared) == message


# --- beside the planner ---------------------------------------------------------------------


@pytest.mark.parametrize("again", [None, "Fines"])
def test_a_planner_that_works_on_it_writes_nothing(
    library: Path,  # noqa: F811
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
    again: str | None,
) -> None:
    add(projects_dir)
    answer = answered({"tickets": [planned("T03")]}, TASK)

    class Discarding(FakeRunner):
        def run(self, *args: Any, **kwargs: Any) -> Any:
            discard(projects_dir)
            if again:  # it gets the same number
                assert add(projects_dir, again) == "F01"
            return super().run(*args, **kwargs)

    before = snapshot(library / "tickets")
    runner = Discarding(plan_transcript(tmp_path / "a.jsonl", answer, spec=TASK))
    why = "F01 was discarded, and is another feature now" if again else "no feature F01"
    with pytest.raises(PlannerError, match=f"nothing changed: {why}"):
        generate_plan(
            "demo",
            runner,
            projects_dir=projects_dir,
            home=home,
            cancel=threading.Event(),
            feature="F01",
        )
    assert snapshot(library / "tickets") == before and not (library / PLAN_FILE).exists()


# --- editing --------------------------------------------------------------------------------


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize(
    ("title", "text", "now"),
    [
        ("Late loans", None, ("Late loans", "One.\n\nTwo.")),
        (None, "New\r\ntext", ("Loan reminders", "New\ntext")),
        ("Late loans", "New", ("Late loans", "New")),
    ],
)
def test_the_title_the_text_or_both(
    library: Path,  # noqa: F811
    projects_dir: Path,
    newline: str,
    title: str | None,
    text: str | None,
    now: tuple[str, str],
) -> None:
    add(projects_dir, text="One.\n\nTwo.")
    path = library / "features/F01-loan-reminders.md"
    path.write_bytes(path.read_bytes().replace(b"\n", newline.encode()))
    old = find_brief(open_plan("demo", projects_dir=projects_dir), "F01")

    def edit(etag: str) -> Any:
        return edit_feature(
            "demo", "F01", text, title=title, if_match=etag, projects_dir=projects_dir
        )

    made = edit(old.etag)
    assert (made.title, made.text, made.file_name, made.created) == (*now, path.name, old.created)
    assert path.read_bytes() == made.source and b"\r" not in made.source
    with pytest.raises(EditConflict) as conflict:
        edit(old.etag)
    assert (conflict.value.etag, path.read_bytes()) == (made.etag, made.source)
    with pytest.raises(TicketValidationError) as error:
        edit_feature("demo", "F01", " ", title="x\x1b", projects_dir=projects_dir)
    assert len(error.value.errors) == 2 and path.read_bytes() == made.source

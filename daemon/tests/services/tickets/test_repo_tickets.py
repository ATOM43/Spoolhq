"""Tickets of a plan in the repository: approved ones in the commit, their status on this
machine, drafts in the workspace (T136)."""

import json
from pathlib import Path

import pytest

from spoolhq.services.git import runner as git_runner
from spoolhq.services.planner import PlannerError, approve_plan
from spoolhq.services.projects import committed
from spoolhq.services.scheduler import (
    NewTicket,
    apply_transition,
    create_ticket,
    edit_ticket,
    ticket_files_lock,
)
from spoolhq.services.tickets import (
    TicketError,
    TicketValidationError,
    list_tickets,
    load_ticket,
    save_ticket,
    ticket_with_etag,
)
from spoolhq.services.tickets.editor import start_edit
from tests.conftest import patch_module, run_git
from tests.repo_plan import (
    LINK,
    REPO_PLAN_ENV,
    SUBMODULE,
    commit_plan,
    commit_special,
    make_repo_project,
    snapshot,
    ticket_text,
)

READ_ONLY = "Changing a plan in the repository isn't supported yet"
STATE = Path(".spoolhq") / "ticket-state.json"


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(REPO_PLAN_ENV, "1")
    files = {
        "tickets/T01-greet.md": ticket_text("T01"),
        "tickets/T02-again.md": ticket_text("T02", depends="T01"),
        "tickets/.T03-hidden.md": "hidden",
        "tickets/notes.txt": "not a ticket",
        "tickets/old/T04-deep.md": ticket_text("T04"),
        "features/F01-x.md": "later",
    }
    return make_repo_project(git_repo, projects_dir, files)


def draft(workspace: Path, name: str, status: str = "draft") -> None:
    ticket_id = name.split("-")[0]
    text = ticket_text(ticket_id, extra=f"status: {status}\n")
    (workspace / "tickets" / name).write_text(text, encoding="utf-8", newline="\n")


def statuses(projects_dir: Path) -> dict[str, str]:
    listing = list_tickets("demo", projects_dir=projects_dir)
    assert listing.invalid == []
    return {ticket.id: ticket.meta.status for ticket in listing.tickets}


def invalid(projects_dir: Path) -> dict[str, list[str]]:
    listing = list_tickets("demo", projects_dir=projects_dir)
    return {entry.file_name: entry.errors for entry in listing.invalid}


# Reading --------------------------------------------------------------------------------


def test_approved_tickets_are_ready_and_drafts_are_drafts(
    workspace: Path, projects_dir: Path
) -> None:
    draft(workspace, "T05-idea.md")
    assert statuses(projects_dir) == {"T01": "ready", "T02": "ready", "T05": "draft"}
    assert load_ticket("demo", "T01", projects_dir=projects_dir).approved
    assert not load_ticket("demo", "T05", projects_dir=projects_dir).approved
    assert not (workspace / STATE).exists()


def test_the_status_is_kept_on_this_machine(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    before = snapshot(git_repo)
    apply_transition("demo", "T01", "running", projects_dir=projects_dir)
    apply_transition("demo", "T01", "done", projects_dir=projects_dir)
    ticket = load_ticket("demo", "T02", projects_dir=projects_dir)
    ticket.meta.tracker_ref = "task-2"
    save_ticket("demo", ticket, projects_dir=projects_dir)
    # Nothing is kept in memory, so this is what a restart reads.
    assert statuses(projects_dir) == {"T01": "done", "T02": "ready"}
    assert load_ticket("demo", "T02", projects_dir=projects_dir).meta.tracker_ref == "task-2"
    assert json.loads((workspace / STATE).read_text(encoding="utf-8")) == {
        "tickets": {
            "T01": {"status": "done", "tracker_ref": None},
            "T02": {"status": "ready", "tracker_ref": "task-2"},
        }
    }
    assert snapshot(git_repo) == before


def test_an_entry_outlives_its_ticket(workspace: Path, git_repo: Path, projects_dir: Path) -> None:
    apply_transition("demo", "T01", "running", projects_dir=projects_dir)
    apply_transition("demo", "T01", "done", projects_dir=projects_dir)
    commit_plan(git_repo, {"tickets/T01-greet.md": None})
    assert statuses(projects_dir) == {"T02": "ready"}
    apply_transition("demo", "T02", "ready", projects_dir=projects_dir)
    commit_plan(git_repo, {"tickets/T01-renamed.md": ticket_text("T01")})
    assert statuses(projects_dir) == {"T01": "done", "T02": "ready"}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "[]",
        "{}x",
        '{"tickets": {"T01": {"status": "finished"}}}',
        '{"tickets": {"T01": {"status": "draft"}}}',
        '{"tickets": {"../x": {}}}',
        '{"other": 1}',
        "[" * 100_000,
    ],
    ids=["empty", "cut", "list", "junk", "status", "draft", "id", "key", "deep"],
)
def test_a_damaged_state_file_is_an_error(workspace: Path, projects_dir: Path, text: str) -> None:
    path = workspace / STATE
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    for call in (
        lambda: list_tickets("demo", projects_dir=projects_dir),
        lambda: load_ticket("demo", "T01", projects_dir=projects_dir),
        lambda: apply_transition("demo", "T01", "running", projects_dir=projects_dir),
    ):
        with pytest.raises(TicketError) as caught:
            call()
        assert str(path) in str(caught.value) and "is damaged" in str(caught.value)
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("line", ["status: done", "tracker_ref: abc"])
def test_an_approved_file_may_not_say_what_is_local(
    workspace: Path, git_repo: Path, projects_dir: Path, line: str
) -> None:
    commit_plan(git_repo, {"tickets/T01-greet.md": ticket_text("T01", extra=f"{line}\n")})
    key = line.split(":")[0]
    message = (
        f".spoolhq/tickets/T01-greet.md: {key}: belongs only on this machine, not in the repository"
    )
    assert invalid(projects_dir) == {"T01-greet.md": [message]}
    with pytest.raises(TicketValidationError, match="belongs only on this machine"):
        load_ticket("demo", "T01", projects_dir=projects_dir)


def test_the_same_id_as_draft_and_approved_names_both(workspace: Path, projects_dir: Path) -> None:
    draft(workspace, "T01-other.md")
    names = ".spoolhq/tickets/T01-greet.md, tickets/T01-other.md"
    assert invalid(projects_dir) == {"T01-other.md": [f"more than one file for T01: {names}"]}
    listing = list_tickets("demo", projects_dir=projects_dir)
    assert [ticket.id for ticket in listing.tickets] == ["T02"]
    with pytest.raises(TicketError, match="T01-greet.md, tickets/T01-other.md"):
        load_ticket("demo", "T01", projects_dir=projects_dir)


def test_a_ticket_in_the_workspace_can_only_be_a_draft(workspace: Path, projects_dir: Path) -> None:
    draft(workspace, "T05-idea.md", status="done")
    ((line,),) = invalid(projects_dir).values()
    assert line.startswith("tickets/T05-idea.md: status: must be draft")
    with pytest.raises(TicketValidationError, match="must be draft"):
        load_ticket("demo", "T05", projects_dir=projects_dir)


@pytest.mark.parametrize(
    ("content", "why"),
    [
        (b"x" * (1024 * 1024 + 1), "is over 1 MB"),
        (b"---\nid: T01\n\xff\n---\n", "not UTF-8 text (invalid byte at offset 12)"),
        (b"---\nid: &a T01\ntitle: *a\n---\n", "YAML aliases (*name) aren't allowed here"),
    ],
    ids=["large", "not text", "aliases"],
)
def test_a_refused_ticket_leaves_the_others(
    workspace: Path, git_repo: Path, projects_dir: Path, content: bytes, why: str
) -> None:
    commit_plan(git_repo, {"tickets/T01-greet.md": content})
    assert invalid(projects_dir) == {"T01-greet.md": [f".spoolhq/tickets/T01-greet.md: {why}"]}
    assert load_ticket("demo", "T02", projects_dir=projects_dir).id == "T02"
    with pytest.raises(TicketError, match="T01-greet.md"):
        load_ticket("demo", "T01", projects_dir=projects_dir)


@pytest.mark.parametrize(("mode", "kind"), [(LINK, "link"), (SUBMODULE, "submodule")])
def test_a_linked_ticket_is_refused(
    workspace: Path, git_repo: Path, projects_dir: Path, mode: str, kind: str
) -> None:
    commit_special(git_repo, ".spoolhq/tickets/T01-greet.md", mode, "../../../secret.md")
    ((line,),) = invalid(projects_dir).values()
    assert line.startswith(f".spoolhq/tickets/T01-greet.md: is a {kind}")


@pytest.mark.parametrize("path", [".spoolhq/", ".spoolhq/tickets"])
def test_a_linked_folder_is_refused(
    workspace: Path, git_repo: Path, projects_dir: Path, path: str
) -> None:
    commit_special(git_repo, path.rstrip("/"), LINK, "../elsewhere")
    with pytest.raises(TicketError, match=f"{path}: is a link"):
        list_tickets("demo", projects_dir=projects_dir)


def test_a_plan_that_is_too_large_lists_nothing(
    workspace: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(committed, "MAX_FILES", 5)
    committed._read.cache_clear()
    with pytest.raises(TicketError, match=r"^\.spoolhq/: has 6 files, at most 5$"):
        list_tickets("demo", projects_dir=projects_dir)


def test_only_the_default_branchs_commit_counts(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    (git_repo / ".spoolhq" / "tickets" / "T01-greet.md").write_text("junk", encoding="utf-8")
    draft_file = git_repo / ".spoolhq" / "tickets" / "T09-new.md"
    draft_file.write_text(ticket_text("T09"), encoding="utf-8")
    assert statuses(projects_dir) == {"T01": "ready", "T02": "ready"}
    draft_file.unlink()
    run_git(git_repo, "checkout", "--quiet", "--force", "-b", "other")
    commit_plan(git_repo, {"tickets/T01-greet.md": None})
    assert statuses(projects_dir) == {"T01": "ready", "T02": "ready"}
    run_git(git_repo, "checkout", "--quiet", "main")
    commit_plan(git_repo, {"tickets/T03-new.md": ticket_text("T03")})
    assert statuses(projects_dir) == {"T01": "ready", "T02": "ready", "T03": "ready"}


def test_a_hundred_tickets_take_three_git_calls_and_then_one(
    workspace: Path, git_repo: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    more = {f"tickets/T{n}-x.md": ticket_text(f"T{n}") for n in range(10, 108)}
    commit_plan(git_repo, more)
    calls: list[str] = []
    real = git_runner.subprocess.run

    def counting(command: list[str], **kwargs: object) -> object:
        calls.append(next(arg for arg in command if arg in KNOWN))
        return real(command, **kwargs)  # type: ignore[call-overload]

    committed._read.cache_clear()
    patch_module(monkeypatch, git_runner, "subprocess", run=counting)
    assert len(statuses(projects_dir)) == 100
    assert calls == ["show-ref", "ls-tree", "cat-file"]
    calls.clear()
    assert len(statuses(projects_dir)) == 100
    assert calls == ["show-ref"]


KNOWN = ("show-ref", "ls-tree", "cat-file", "rev-parse")


# Changing -------------------------------------------------------------------------------


def test_the_etag_follows_the_file_and_the_status(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    _, first = ticket_with_etag("demo", "T01", projects_dir=projects_dir)
    apply_transition("demo", "T01", "running", projects_dir=projects_dir)
    _, second = ticket_with_etag("demo", "T01", projects_dir=projects_dir)
    text = ticket_text("T01").replace("Say hello.", "Say it.")
    commit_plan(git_repo, {"tickets/T01-greet.md": text})
    _, third = ticket_with_etag("demo", "T01", projects_dir=projects_dir)
    assert len({first, second, third}) == 3


def test_a_new_ticket_is_a_draft_with_the_next_id(workspace: Path, projects_dir: Path) -> None:
    new = NewTicket(title="More", done_when="- [ ] works", depends_on=["T02"], estimate_h=1)
    ticket = create_ticket("demo", new, projects_dir=projects_dir)
    assert (ticket.id, ticket.meta.status) == ("T03", "draft")
    assert (workspace / "tickets" / ticket.file_name).is_file()


def test_a_draft_can_be_edited(workspace: Path, projects_dir: Path) -> None:
    draft(workspace, "T05-idea.md")
    ticket = load_ticket("demo", "T05", projects_dir=projects_dir)
    meta = ticket.meta.model_copy(update={"title": "Better"})
    edit_ticket("demo", "T05", meta, ticket.body, projects_dir=projects_dir)
    assert load_ticket("demo", "T05", projects_dir=projects_dir).meta.title == "Better"


@pytest.mark.parametrize(
    "change", ["title", "body", "to draft", "in the editor", "draft to ready", "approve"]
)
def test_a_change_to_the_plan_is_refused_and_changes_nothing(
    workspace: Path, git_repo: Path, projects_dir: Path, change: str
) -> None:
    draft(workspace, "T05-idea.md")
    apply_transition("demo", "T02", "ready", projects_dir=projects_dir)
    before, tip = snapshot(workspace, git_repo), run_git(git_repo, "rev-parse", "main")
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    with pytest.raises((TicketError, PlannerError)) as caught:
        if change == "title":
            meta = ticket.meta.model_copy(update={"title": "x"})
            edit_ticket("demo", "T01", meta, ticket.body, projects_dir=projects_dir)
        elif change == "body":
            body = ticket.body + "- [ ] more\n"
            edit_ticket("demo", "T01", ticket.meta, body, projects_dir=projects_dir)
        elif change == "to draft":
            apply_transition("demo", "T01", "draft", projects_dir=projects_dir)
        elif change == "in the editor":
            start_edit("demo", "T01", projects_dir=projects_dir, environ={"EDITOR": "none"})
        elif change == "draft to ready":
            apply_transition("demo", "T05", "ready", projects_dir=projects_dir)
        else:
            approve_plan("demo", projects_dir=projects_dir)
    assert str(caught.value) == READ_ONLY
    assert snapshot(workspace, git_repo) == before
    assert run_git(git_repo, "rev-parse", "main") == tip


def test_a_status_edit_takes_the_lock_of_every_process(workspace: Path, projects_dir: Path) -> None:
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    edited = edit_ticket("demo", "T01", ticket.meta, ticket.body, projects_dir=projects_dir)
    assert edited.approved
    with ticket_files_lock(workspace):  # it was let go
        pass

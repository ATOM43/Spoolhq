"""Tickets of a plan in the repository: approved ones in the commit, their status on this
machine, drafts in the workspace (T136)."""

import json
import re
from pathlib import Path

import pytest

from spoolhq.services.git import runner as git_runner
from spoolhq.services.projects import committed, edit_lock
from spoolhq.services.scheduler import (
    NewTicket,
    TicketLockedError,
    apply_transition,
    create_ticket,
    edit_ticket,
    ticket_files_lock,
)
from spoolhq.services.tickets import (
    TicketError,
    TicketValidationError,
    commit_ticket,
    list_tickets,
    load_ticket,
    save_ticket,
    ticket_with_etag,
)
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


def draft(workspace: Path, name: str, status: str = "draft", more: str = "") -> None:
    ticket_id = name.split("-")[0]
    text = ticket_text(ticket_id, extra=f"status: {status}\n") + more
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
    draft(workspace, "T01-other.md", more="- [ ] It waves\n")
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


def edit(projects_dir: Path, ticket_id: str = "T01", body: str = "", **meta: object) -> None:
    ticket = load_ticket("demo", ticket_id, projects_dir=projects_dir)
    new = ticket.meta.model_copy(update=meta)
    edit_ticket("demo", ticket_id, new, ticket.body + body, projects_dir=projects_dir)


def last_commit(repo: Path) -> tuple[str, list[str]]:
    """Its message and files."""
    out = run_git(repo, "show", "--format=%B%x00", "--name-only", "main")
    message, _, files = out.partition("\0")
    return message.strip(), files.split()


@pytest.mark.parametrize("change", ["title", "body", "both"])
def test_an_edit_is_one_commit_of_that_file(
    workspace: Path, git_repo: Path, projects_dir: Path, change: str
) -> None:
    text = ticket_text("T01").replace("phase: 2\n", "phase: 2   # mine\n").replace("\n", "\r\n")
    tip = commit_plan(git_repo, {"tickets/T01-greet.md": text})
    evil = "Greet\nCo-authored-by: Eve <eve@example.invalid>"
    body = "" if change == "title" else "- [ ] It waves\r\n"
    edit(projects_dir, body=body, **({} if change == "body" else {"title": evil}))
    assert run_git(git_repo, "rev-parse", "main^").strip() == tip
    assert last_commit(git_repo) == ("docs: edit T01", [".spoolhq/tickets/T01-greet.md"])
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    assert ticket.meta.title == ("Greet T01" if change == "body" else evil)
    assert "phase: 2   # mine\r\n" in ticket.source and "status" not in ticket.source
    assert ticket.body.endswith(body or "says hello\r\n") and "\n" not in ticket.source.replace(
        "\r\n", ""
    )
    assert run_git(git_repo, "status", "--porcelain") == ""
    assert not (workspace / STATE).exists()
    commit = run_git(git_repo, "rev-parse", "main")
    edit(projects_dir)  # the same again
    assert run_git(git_repo, "rev-parse", "main") == commit


def test_a_new_status_or_reference_stays_out_of_the_commit(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    apply_transition("demo", "T01", "running", projects_dir=projects_dir)
    apply_transition("demo", "T01", "blocked", projects_dir=projects_dir)
    tip = run_git(git_repo, "rev-parse", "main")
    edit(projects_dir, status="ready")
    assert run_git(git_repo, "rev-parse", "main") == tip
    edit(projects_dir, title="Better", tracker_ref="task-1")
    assert run_git(git_repo, "rev-parse", "main^") == tip
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    assert (ticket.meta.title, ticket.meta.status) == ("Better", "ready")
    assert ticket.meta.tracker_ref == "task-1" and "task-1" not in ticket.source


@pytest.mark.parametrize("change", ["back to draft", "edit to draft", "draft to ready", "running"])
def test_what_is_refused_changes_nothing(
    workspace: Path, git_repo: Path, projects_dir: Path, change: str
) -> None:
    draft(workspace, "T05-idea.md")
    if change == "running":
        apply_transition("demo", "T01", "running", projects_dir=projects_dir)
    before, tip = snapshot(workspace, git_repo), run_git(git_repo, "rev-parse", "main")
    message = "^T01 is approved and in the repository; edit it instead$"
    with pytest.raises((TicketError, TicketLockedError)) as caught:
        if change == "back to draft":
            apply_transition("demo", "T01", "draft", projects_dir=projects_dir)
        elif change == "edit to draft":
            edit(projects_dir, title="x", status="draft")
        elif change == "draft to ready":
            message = "^T05 is a draft; approving the plan makes it ready$"
            apply_transition("demo", "T05", "ready", projects_dir=projects_dir)
        else:
            message = "^T01 is locked while running$"
            edit(projects_dir, title="x")
    assert re.search(message, str(caught.value))
    assert snapshot(workspace, git_repo) == before
    assert run_git(git_repo, "rev-parse", "main") == tip


def test_an_edit_that_could_not_be_read_again_is_never_committed(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    before, tip = snapshot(workspace, git_repo), run_git(git_repo, "rev-parse", "main")
    with pytest.raises(TicketError, match=r"T01-greet.md: is over 1 MB"):
        edit(projects_dir, body="x" * (1024 * 1024))
    assert snapshot(workspace, git_repo) == before
    assert run_git(git_repo, "rev-parse", "main") == tip
    # Someone's second T01 must not be joined by an edit of the first.
    commit_plan(git_repo, {"tickets/T07-seven.md": ticket_text("T07")})
    text = ticket_text("T07").encode("utf-8")
    opened = load_ticket("demo", "T07", projects_dir=projects_dir)
    commit_plan(git_repo, {"tickets/T07-also.md": text})
    with edit_lock(workspace), pytest.raises(TicketError, match="more than one file for T07"):
        commit_ticket("demo", opened, opened.source + "- [ ] x\n", projects_dir=projects_dir)


def test_a_leftover_draft_counts_for_nothing_and_goes_at_the_next_change(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    left = ticket_text("T01", extra="tracker_ref: t-1\nstatus: draft\n").replace("\n", "\r\n")
    path = workspace / "tickets" / "T01-greet.md"
    path.write_bytes(left.encode("utf-8"))
    draft(workspace, "T05-idea.md")
    assert statuses(projects_dir) == {"T01": "ready", "T02": "ready", "T05": "draft"}
    assert load_ticket("demo", "T01", projects_dir=projects_dir).approved and path.exists()
    edit(projects_dir, title="Better")  # after this it would be another ticket
    assert statuses(projects_dir) == {"T01": "ready", "T02": "ready", "T05": "draft"}
    assert not path.exists() and (workspace / "tickets" / "T05-idea.md").exists()


def test_a_status_edit_takes_the_lock_of_every_process(workspace: Path, projects_dir: Path) -> None:
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    edited = edit_ticket("demo", "T01", ticket.meta, ticket.body, projects_dir=projects_dir)
    assert edited.approved
    with ticket_files_lock(workspace):  # it was let go
        pass

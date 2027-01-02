"""The guards' git diffs: the notes guard (only the attempts' own changes to the notes
files count) and the files the file-size gate checks."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from spoolhq.services.gates import FileChange, GateRun, GateStatus
from spoolhq.services.git import CommitFiles
from spoolhq.services.notes import OWN, ROOT, NotesHome
from spoolhq.services.projects import Project
from spoolhq.services.projects.model import GatesSettings
from spoolhq.services.runloop import quality
from spoolhq.services.runloop.guards import (
    attempt_message,
    changed_files,
    edited_notes,
    off_limits,
    ticket_changes,
)
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.resolver import RESOLVER_AUTHOR
from spoolhq.services.tickets import Ticket
from spoolhq.services.uispec import SCREENS_DIR, SPEC_FILE
from spoolhq.services.uispec.files import FIRST_LINE
from tests.conftest import commit_file, run_git
from tests.services.runloop.conftest import gate_result

# CI runners have no git config, so the commits need an identity from the environment.
pytestmark = pytest.mark.usefixtures("git_identity")


def ctx(repo: Path, base: str) -> RunContext:
    worktree = SimpleNamespace(path=repo, base_sha=base)
    project = SimpleNamespace(default_branch="main")
    return cast(
        RunContext,
        SimpleNamespace(worktree=worktree, ticket_id="T01", project=project, notes_home=ROOT),
    )


def branch(repo: Path) -> str:
    """``main`` with a PROGRESS.md, then a ``feat`` branch checked out; its base."""
    base = commit_file(repo, "PROGRESS.md", "# Progress\n", "notes")
    run_git(repo, "checkout", "--quiet", "-b", "feat")
    return base


def test_an_attempt_editing_a_notes_file_counts(git_repo: Path) -> None:
    base = branch(git_repo)
    commit_file(git_repo, "PROGRESS.md", "# Mine\n", attempt_message("T01", 1))
    commit_file(git_repo, "hello.py", "x = 1\n", attempt_message("T01", 2))
    assert edited_notes(ctx(git_repo, base)) == ["PROGRESS.md"]


def test_main_changing_a_notes_file_meanwhile_does_not_count(git_repo: Path) -> None:
    base = branch(git_repo)
    commit_file(git_repo, "hello.py", "x = 1\n", attempt_message("T01", 1))
    run_git(git_repo, "checkout", "--quiet", "main")
    main = commit_file(git_repo, "PROGRESS.md", "# Progress\n\nMore.\n", "main moved")
    run_git(git_repo, "checkout", "--quiet", "feat")
    run_git(git_repo, "merge", "--quiet", "--no-edit", "-m", "spool: merge main into feat", "main")
    commit_file(git_repo, "bye.py", "y = 1\n", attempt_message("T01", 2))
    assert edited_notes(ctx(git_repo, base)) == []
    assert edited_notes(ctx(git_repo, main)) == []


def test_a_resolved_conflict_merge_by_an_attempt_does_not_count_main(git_repo: Path) -> None:
    branch(git_repo)
    commit_file(git_repo, "hello.py", "x = 1\n", attempt_message("T01", 1))
    run_git(git_repo, "checkout", "--quiet", "main")
    main = commit_file(git_repo, "PROGRESS.md", "# Progress\n\nMore.\n", "main moved")
    run_git(git_repo, "checkout", "--quiet", "feat")
    run_git(git_repo, "merge", "--quiet", "--no-edit", "-m", attempt_message("T01", 2), "main")
    # The integrator sets the base to the main it merged in (decision 394).
    assert edited_notes(ctx(git_repo, main)) == []


def test_spoolhqs_own_squash_on_a_pull_request_branch_does_not_count(git_repo: Path) -> None:
    base = branch(git_repo)
    commit_file(git_repo, "PROGRESS.md", "# Progress\n\n### T01\n", "T01: Say hello")
    commit_file(git_repo, "hello.py", "x = 2\n", attempt_message("T01", 2))
    assert edited_notes(ctx(git_repo, base)) == []
    commit_file(git_repo, "PROGRESS.md", "# Mine\n", attempt_message("T01", 3))
    assert edited_notes(ctx(git_repo, base)) == ["PROGRESS.md"]


def test_moving_a_notes_file_away_counts(git_repo: Path) -> None:
    base = branch(git_repo)
    run_git(git_repo, "mv", "PROGRESS.md", "old.md")
    run_git(git_repo, "commit", "--quiet", "--no-verify", "-m", attempt_message("T01", 1))
    assert edited_notes(ctx(git_repo, base)) == ["PROGRESS.md"]


def test_changed_files_come_with_their_content_before_the_ticket(git_repo: Path) -> None:
    branch(git_repo)
    commit_file(git_repo, "old.py", "a\n", "main file")
    base = commit_file(git_repo, "keep.txt", "k\n", "main file")
    run_git(git_repo, "branch", "-f", "main", "HEAD")
    commit_file(git_repo, "new.py", "n\n", attempt_message("T01", 1))
    commit_file(git_repo, "old.py", "a\nb\n", attempt_message("T01", 1))
    run_git(git_repo, "mv", "keep.txt", "moved.txt")
    run_git(git_repo, "commit", "--quiet", "--no-verify", "-m", attempt_message("T01", 2))
    assert sorted(changed_files(ctx(git_repo, base))) == [
        ("moved.txt", b"k\n"),
        ("new.py", None),
        ("old.py", b"a\n"),
    ]


def test_main_merged_into_the_branch_is_not_the_tickets_change(git_repo: Path) -> None:
    base = branch(git_repo)
    commit_file(git_repo, "mine.py", "x\n", attempt_message("T01", 1))
    run_git(git_repo, "checkout", "--quiet", "main")
    commit_file(git_repo, "theirs.py", "y\n", "main moved")
    run_git(git_repo, "checkout", "--quiet", "feat")
    run_git(git_repo, "merge", "--quiet", "--no-edit", "-m", "spool: merge main into feat", "main")
    assert changed_files(ctx(git_repo, base)) == [("mine.py", None)]


def test_ticket_changes_include_deletions_renames_and_numbered_added_lines(
    git_repo: Path,
) -> None:
    branch(git_repo)
    commit_file(git_repo, "gone.py", "g\n", "main file")
    commit_file(git_repo, "keep.py", "a\nb\nc\n", "main file")
    base = commit_file(git_repo, "old_name.py", "same\n" * 20, "main file")
    run_git(git_repo, "branch", "-f", "main", "HEAD")
    run_git(git_repo, "rm", "--quiet", "gone.py")
    run_git(git_repo, "mv", "old_name.py", "new_name.py")
    (git_repo / "keep.py").write_text("a\n++x\nb\nc\nd\n", encoding="utf-8", newline="\n")
    run_git(git_repo, "add", "-A")
    run_git(git_repo, "commit", "--quiet", "--no-verify", "-m", attempt_message("T01", 1))
    found = {change.path: change for change in ticket_changes(ctx(git_repo, base))}
    assert found["gone.py"] == FileChange("gone.py", b"g\n", deleted=True)
    assert found["keep.py"].added == ((2, "++x"), (5, "d"))
    assert found["new_name.py"].old_path == "old_name.py"
    assert found["new_name.py"].added == ()


@pytest.mark.parametrize("home", [ROOT, OWN])
def test_what_is_off_limits_is_what_the_guards_refuse(git_repo: Path, home: NotesHome) -> None:
    project = Project.model_construct(gates=GatesSettings(acceptance_dir="tests/cases/"))
    notes = (home.progress, home.decisions, f"{home.progress_dir}/", f"{home.decisions_dir}/")
    (git_repo / "docs/ui").mkdir(parents=True)
    # A repository's own page by that name is an ordinary file.
    base = commit_file(git_repo, SPEC_FILE, "# Our own\n", "own")
    files = CommitFiles(git_repo, base)
    assert off_limits(files, project, home) == (*notes, "tests/cases/", ".spoolhq/")
    base = commit_file(git_repo, SPEC_FILE, f"{FIRST_LINE}\n# UI\n", "spec")
    files = CommitFiles(git_repo, base)
    ui = (SPEC_FILE, f"{SCREENS_DIR}/")
    assert off_limits(files, project, home) == (*notes, *ui, "tests/cases/", ".spoolhq/")


@pytest.mark.parametrize("author", ["T01 <t01@localhost>", RESOLVER_AUTHOR])
def test_the_file_size_gate_leaves_out_what_the_implementer_may_not_change(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch, author: str
) -> None:
    """A real run was blocked for good: the resolver grew the case file from 570 to 580."""
    monkeypatch.setattr(
        quality, "acceptance_gate", lambda *_: gate_result("acceptance", GateStatus.PASSED)
    )
    monkeypatch.setattr(quality, "sweep", lambda *_: None)

    def write(*names: str, lines: int) -> None:
        for name in names:
            (git_repo / name).parent.mkdir(parents=True, exist_ok=True)
            (git_repo / name).write_bytes(b"x\n" * lines)
        run_git(git_repo, "add", "-A")
        args = ("commit", "--quiet", "--no-verify", f"--author={author}", "-m", "files")
        run_git(git_repo, *args)

    cases = "tests/acceptance/T01.yaml"
    write(cases, "src/big.py", lines=570)
    base = branch(git_repo)
    write(cases, "PROGRESS.md", "docs/progress/T01.md", ".spoolhq/tickets/T01.md", lines=580)
    context = ctx(git_repo, base)
    context.project.gates = GatesSettings(max_file_lines_exempt=[])
    context.ticket = cast(
        Ticket, SimpleNamespace(done_when=[], meta=SimpleNamespace(allow_deletions=[]))
    )

    def sizes() -> tuple[GateStatus, str]:
        results, _, _ = quality.builtin_gates(context, GateRun(()))
        size = next(result for result in results if result.name == "file_size")
        return size.status, size.excerpt

    assert sizes() == (GateStatus.PASSED, "")
    write("src/big.py", lines=580)
    grew = "src/big.py grew from 570 to 580 lines; it was already over the limit"
    assert sizes() == (GateStatus.FAILED, grew)

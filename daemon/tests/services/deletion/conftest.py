"""A project ``demo`` with work in progress, in a repository the user also works in."""

from dataclasses import dataclass
from pathlib import Path

import pytest

from spoolhq.services.deletion import Folders
from spoolhq.services.git import WorktreeManager
from spoolhq.services.projects import init_project
from spoolhq.services.runs import RunLog
from tests.conftest import commit_file, run_git, set_identity


@dataclass(frozen=True)
class Demo:
    folders: Folders
    repo: Path
    workspace: Path
    manager: WorktreeManager
    before: dict[str, object]
    """The repository before SpoolHQ worked in it."""


def snapshot(repo: Path) -> dict[str, object]:
    """The user's side of a repository: every file, and what git knows (not its objects,
    which a deleted branch leaves behind)."""
    files = {
        path.relative_to(repo).as_posix(): path.read_bytes()
        for path in sorted(repo.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(repo).parts
    }
    git = {
        " ".join(args): run_git(repo, *args)
        for args in (
            ("for-each-ref",),
            ("config", "--local", "--list"),
            ("worktree", "list", "--porcelain"),
            ("status", "--porcelain"),
            ("stash", "list"),
        )
    }
    return {**files, **git, "HEAD": (repo / ".git" / "HEAD").read_bytes()}


@pytest.fixture
def folders(projects_dir: Path, tmp_path: Path, home: Path) -> Folders:
    return Folders(projects_dir, tmp_path / "worktrees", home)


@pytest.fixture
def demo(
    git_repo: Path, folders: Folders, tmp_path: Path, isolated_git: None, gate_caches: Path
) -> Demo:
    set_identity(git_repo)
    commit_file(git_repo, "app.py", "print('hi')\n", "T01: merged")
    run_git(git_repo, "tag", "ticket/T01")
    # The user's own: a branch named like SpoolHQ's, one renamed from it, a worktree, edits.
    run_git(git_repo, "branch", "feat/T09-mine")
    run_git(git_repo, "branch", "renamed")
    run_git(git_repo, "config", "branch.renamed.spoolhq", "3")
    run_git(git_repo, "worktree", "add", "--quiet", "-b", "side", str(tmp_path / "side"))
    before_edit = snapshot(git_repo)
    workspace = init_project("demo", git_repo, projects_dir=folders.projects_dir).path
    manager = WorktreeManager(git_repo, "demo", "main", folders.worktrees_dir)
    for ticket_id in ("T02", "T03"):
        tree = manager.create(ticket_id, "Work", 1)
        commit_file(tree.path, "new.py", "x = 1\n", f"{ticket_id}: wip")
    manager.teardown("T03", delete_branch=False)  # a branch without a worktree
    (workspace / "tickets" / "T02-work.md").write_text("not valid\n", encoding="utf-8")
    with RunLog(workspace, daemon_instance="test") as log:
        log.start_run("T02")
    (gate_caches / "demo" / "uv").mkdir(parents=True)
    (gate_caches / "other").mkdir()
    (git_repo / "notes.txt").write_text("mine\n", encoding="utf-8")
    before = before_edit | {"notes.txt": b"mine\n", "status --porcelain": "?? notes.txt\n"}
    return Demo(folders, git_repo, workspace, manager, before)

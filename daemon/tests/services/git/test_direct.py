"""SpoolHQ's own commits to the default branch, made from a throwaway worktree."""

from pathlib import Path

import pytest

from spoolhq.services.git import (
    BranchMovedError,
    GitError,
    RepoNotReadyError,
    commit_file,
    commit_files,
)
from tests.conftest import run_git

pytestmark = pytest.mark.usefixtures("git_identity")


def test_a_checked_out_main_moves_forward_and_its_checkout_follows(git_repo: Path) -> None:
    before = run_git(git_repo, "rev-parse", "main").strip()
    sha = commit_file(git_repo, "main", "tests/acceptance/T01.yaml", b"ticket: T01\n", "spool: x")
    assert sha == run_git(git_repo, "rev-parse", "main").strip()
    assert run_git(git_repo, "rev-parse", "main~1").strip() == before
    assert run_git(git_repo, "show", "main:tests/acceptance/T01.yaml") == "ticket: T01\n"
    assert (git_repo / "tests" / "acceptance" / "T01.yaml").exists()  # CRLF under autocrlf
    assert run_git(git_repo, "status", "--porcelain") == ""
    assert run_git(git_repo, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_the_same_content_again_commits_nothing(git_repo: Path) -> None:
    commit_file(git_repo, "main", "a.yaml", b"x\n", "spool: x")
    head = run_git(git_repo, "rev-parse", "main")
    assert commit_file(git_repo, "main", "a.yaml", b"x\n", "spool: x") is None
    assert run_git(git_repo, "rev-parse", "main") == head


def test_a_branch_not_checked_out_moves_by_update_ref(git_repo: Path) -> None:
    run_git(git_repo, "checkout", "--quiet", "-b", "other")
    sha = commit_file(git_repo, "main", "a.yaml", b"x\n", "spool: x")
    assert run_git(git_repo, "rev-parse", "main").strip() == sha
    assert not (git_repo / "a.yaml").exists()


def test_several_files_and_a_deletion_are_one_commit(git_repo: Path) -> None:
    commit_file(git_repo, "main", "docs/old.md", b"x\n", "spool: x")
    base = run_git(git_repo, "rev-parse", "main").strip()
    files = {"docs/a.md": b"a\n", "b.md": b"b\n", "docs/old.md": None}
    sha = commit_files(git_repo, "main", files, "spool: y", base=base)
    changed = run_git(git_repo, "show", "--format=%P", "--name-status", "main").split()
    assert changed == [base, "A", "b.md", "A", "docs/a.md", "D", "docs/old.md"]
    assert sha is not None and not (git_repo / "docs" / "old.md").exists()
    with pytest.raises(BranchMovedError, match="main moved while SpoolHQ was committing c.md"):
        commit_files(git_repo, "main", {"c.md": b"c\n"}, "spool: z", base=base)
    assert run_git(git_repo, "rev-parse", "main").strip() == sha


def test_a_dirty_main_checkout_or_a_missing_branch_is_refused(git_repo: Path) -> None:
    (git_repo / "dirty.txt").write_text("x", encoding="utf-8")
    with pytest.raises(RepoNotReadyError):
        commit_file(git_repo, "main", "a.yaml", b"x\n", "spool: x")
    with pytest.raises(GitError, match="no branch 'nope'"):
        commit_file(git_repo, "nope", "a.yaml", b"x\n", "spool: x")


def test_a_path_through_a_symlink_out_of_the_repo_is_refused(
    git_repo: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (git_repo / "tests").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need privileges here")
    run_git(git_repo, "add", "tests")
    run_git(git_repo, "commit", "--quiet", "--no-verify", "-m", "link")
    with pytest.raises(GitError, match="leaves the repository through a symlink"):
        commit_file(git_repo, "main", "tests/new/T01.yaml", b"x\n", "spool: x")
    assert list(outside.iterdir()) == []

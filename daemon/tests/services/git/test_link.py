"""The worktree's ``.git`` and the folder it leads to (T132)."""

import os
import shutil
from pathlib import Path

import pytest

from spoolhq.services.git import (
    GitError,
    WorktreeLinkError,
    check_link,
    git_folder,
    worktree_link,
)
from tests.conftest import run_git

pytestmark = pytest.mark.integration


@pytest.fixture
def worktree(git_repo: Path, tmp_path: Path) -> Path:
    path = tmp_path / "wt"
    run_git(git_repo, "worktree", "add", "--quiet", "-b", "spool/T01", str(path))
    return path


def test_the_folder_is_the_main_repositorys_from_either_side(
    git_repo: Path, worktree: Path
) -> None:
    assert git_folder(git_repo) == git_folder(worktree) == (git_repo / ".git").resolve()


def test_a_folder_without_a_repository_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    for folder in (tmp_path / "plain", tmp_path / "gone"):
        with pytest.raises(GitError, match="cannot find the git folder of"):
            git_folder(folder)


def test_an_untouched_link_passes(git_repo: Path, worktree: Path) -> None:
    before = worktree_link(git_repo, worktree)
    assert before == (worktree / ".git").read_bytes()
    check_link(worktree, before)


def test_relative_links_are_understood(git_repo: Path, worktree: Path) -> None:
    # What git writes with worktree.useRelativePaths.
    folder = git_repo / ".git" / "worktrees" / "wt"
    link = f"gitdir: {Path(os.path.relpath(folder, worktree)).as_posix()}\n"
    (worktree / ".git").write_text(link, encoding="utf-8", newline="\n")
    back = Path(os.path.relpath(worktree / ".git", folder)).as_posix()
    (folder / "gitdir").write_text(f"{back}\n", encoding="utf-8", newline="\n")
    assert worktree_link(git_repo, worktree) == link.encode()


def tamper(worktree: Path, how: str) -> None:
    link = worktree / ".git"
    content = link.read_bytes()
    if how == "appended":
        link.write_bytes(content + b"x\n")
        return
    link.unlink()
    if how == "folder":
        shutil.copytree(worktree.parent / "repo" / ".git", link)
    elif how == "link":  # the same content, but not the file itself
        (worktree / "elsewhere").write_bytes(content)
        link.symlink_to(worktree / "elsewhere")
    elif how == "elsewhere":
        (worktree / "evil").mkdir()
        link.write_text(f"gitdir: {worktree / 'evil'}\n", encoding="utf-8", newline="\n")


@pytest.mark.parametrize("how", ["removed", "folder", "elsewhere", "appended"])
def test_a_changed_link_is_an_error_both_ways(git_repo: Path, worktree: Path, how: str) -> None:
    before = worktree_link(git_repo, worktree)
    tamper(worktree, how)
    with pytest.raises(WorktreeLinkError):
        check_link(worktree, before)
    with pytest.raises(WorktreeLinkError):
        worktree_link(git_repo, worktree)


@pytest.mark.usefixtures("symlinks")
def test_a_symlink_is_never_followed(git_repo: Path, worktree: Path) -> None:
    before = worktree_link(git_repo, worktree)
    tamper(worktree, "link")
    for check in (
        lambda: check_link(worktree, before),
        lambda: worktree_link(git_repo, worktree),
    ):
        with pytest.raises(WorktreeLinkError, match="no longer a regular file"):
            check()


def test_the_folder_of_another_worktree_is_refused(
    git_repo: Path, worktree: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    run_git(git_repo, "worktree", "add", "--quiet", "-b", "spool/T02", str(other))
    shutil.copyfile(other / ".git", worktree / ".git")
    with pytest.raises(WorktreeLinkError, match="doesn't lead to the folder"):
        worktree_link(git_repo, worktree)

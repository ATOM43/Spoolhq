"""``.spoolhq/`` in a worktree that hides it: what turns up there, and its index entries (T157)."""

import os
from pathlib import Path

from spoolhq.services.git.link import WorktreeLinkError
from spoolhq.services.git.remove import remove_path
from spoolhq.services.git.repo import has_plan, uses_sparse_checkout
from spoolhq.services.git.runner import run_git, run_git_bytes
from spoolhq.services.git.sparse import PLAN_DIR, hides_plan, own_git_folder, write_patterns


class PlanFolderError(WorktreeLinkError):
    """What is in the plan's folder can't be removed."""


def empty_plan_folder(worktree: Path) -> list[str]:
    """Remove what is at ``.spoolhq`` in a worktree that hides it, a link as a link; the names
    of what was there. Runs no git command and follows no link."""
    folder = worktree / PLAN_DIR
    if not os.path.lexists(folder) or not hides_plan(worktree):
        return []
    link = folder.is_symlink() or folder.is_junction()
    found = [] if link else _names(worktree, folder)
    try:
        if folder.is_junction():  # Windows: rmtree refuses one
            folder.rmdir()
        else:
            remove_path(folder)
    except OSError as exc:
        path = Path(str(exc.filename or folder))
        name = path.relative_to(worktree).as_posix() if path.is_relative_to(worktree) else PLAN_DIR
        raise PlanFolderError(f"cannot remove {name}: {exc.strerror or exc}") from exc
    return found or [PLAN_DIR]


def _names(worktree: Path, folder: Path) -> list[str]:
    paths = [
        Path(at, name)
        for at, folders, files in os.walk(folder)
        for name in [*files, *(f for f in folders if Path(at, f).is_symlink())]
    ]
    return sorted(path.relative_to(worktree).as_posix() for path in paths)


def hide_plan(worktree: Path, ref: str | None = None) -> None:
    """Put the plan's index entries to what they are at ``ref`` and mark each as not on disk.
    By default that is the branch's last commit, or during a merge the commit merged in, which
    has main's plan. Git drops a mark when a file turns up there, and ``git add -A`` would then
    commit the file as deleted once it is gone."""
    if ref is None:
        folder = own_git_folder(worktree)
        merging = folder is not None and (folder / "MERGE_HEAD").exists()
        ref = "MERGE_HEAD" if merging else "HEAD"
    run_git(["reset", "--quiet", ref, "--", PLAN_DIR], worktree).check()
    paths = run_git_bytes(["ls-files", "-z", "--", PLAN_DIR], worktree, stdin=b"")
    if paths:
        run_git_bytes(["update-index", "-z", "--skip-worktree", "--stdin"], worktree, stdin=paths)


def hide_coming_plan(worktree: Path, ref: str) -> None:
    """Before ``ref`` is merged: a worktree from before the plan moved into the repository
    hides it from now on, so the merge doesn't bring it to the disk (T159)."""
    if not (worktree / ".git").is_file() or hides_plan(worktree):  # a checkout of the user's
        return
    if not has_plan(worktree, ref) or has_plan(worktree, "HEAD"):
        return
    if not uses_sparse_checkout(worktree):
        write_patterns(worktree)


def take_merged_plan(worktree: Path) -> None:
    """During a merge: the plan is the one of the commit merged in, conflicts included."""
    if hides_plan(worktree):
        empty_plan_folder(worktree)  # git writes a file with conflicts to the disk
        hide_plan(worktree)
        return
    remove_path(worktree / PLAN_DIR)
    run_git(["reset", "--quiet", "MERGE_HEAD", "--", PLAN_DIR], worktree).check()
    if run_git(["ls-files", "--", PLAN_DIR], worktree).check().stdout:
        run_git(["restore", "--", PLAN_DIR], worktree).check()

"""SpoolHQ's own commits to the default branch, made by code and not by an agent.

The files are written and committed in a throwaway detached worktree, then the branch is
moved with ``advance`` (``merge --ff-only`` when it is checked out, so the user's
checkout follows; ``update-ref`` otherwise). The main checkout is never written to. With a
remote the commit is pushed before the branch moves (``own.py``).
"""

import logging
import os
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath

from spoolhq.services.git.integrate import advance, ensure_main_ready
from spoolhq.services.git.integrate import commit as commit_staged
from spoolhq.services.git.own import BranchMovedError, publish
from spoolhq.services.git.repo import branch_sha
from spoolhq.services.git.runner import GitError, run_git

logger = logging.getLogger(__name__)

# Also in a repository whose own sparse checkout leaves some of them out.
_ALL_FILES = ("-c", "core.sparseCheckout=false")


def commit_file(repo: Path, branch: str, path: str, data: bytes, message: str) -> str | None:
    """``commit_files`` for one file."""
    return commit_files(repo, branch, {path: data}, message)


def commit_files(
    repo: Path,
    branch: str,
    files: Mapping[str, bytes | None],
    message: str,
    *,
    base: str | None = None,
    remote: str | None = None,
    what: str = "",
    check: Callable[[str], None] | None = None,
) -> str | None:
    """Commit ``files`` (repo-relative POSIX path → content, None to delete a tracked file)
    on ``branch``; the new commit, or ``None`` when that changes nothing. With a ``remote``,
    which must have ``base``, it is pushed first (``what`` names it in errors); when the
    local branch can't follow then, the next ``catch_up`` moves it. ``check`` gets the commit
    before anything has it; what it raises stops everything.

    Raises GitError (a RepoNotReadyError for a dirty checkout of ``branch``, a
    BranchMovedError when it isn't at ``base`` any more or moves meanwhile) and refuses a
    path that leaves the repository through a symlink.
    """
    old = branch_sha(repo, branch)
    if old is None:
        raise GitError(f"no branch {branch!r} in {repo}")
    moved = f"{branch} moved while SpoolHQ was committing {what or ', '.join(files)}; try again"
    if base is not None and old != base:
        raise BranchMovedError(moved)
    ensure_main_ready(repo, branch)
    with tempfile.TemporaryDirectory(prefix="spoolhq-commit-", ignore_cleanup_errors=True) as tmp:
        worktree = Path(tmp) / "wt"
        add = ["worktree", "add", "--detach", "--quiet", str(worktree), old]
        run_git([*_ALL_FILES, *add], repo).check()
        try:
            for path, data in files.items():
                target = worktree / path
                _check_links(worktree, path)
                if data is None:
                    target.unlink()
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
            # Forced: a `.gitignore` may cover the plan. Literal: only these files, no pattern.
            # From a file: a whole plan's names are too long for a command line on Windows.
            names = Path(tmp) / "paths"
            names.write_bytes("\0".join(files).encode("utf-8"))
            exact = ["--literal-pathspecs", "add", "--force"]
            exact += [f"--pathspec-from-file={names}", "--pathspec-file-nul"]
            run_git([*_ALL_FILES, *exact], worktree).check()
            if run_git(["diff", "--cached", "--quiet"], worktree).returncode == 0:
                return None
            sha = commit_staged(worktree, message)
            if check is not None:
                check(sha)
            if remote is not None:
                publish(repo, remote, branch, sha, old, what)
                _follow(repo, branch, sha, old)
            elif not advance(repo, branch, sha, old):
                raise BranchMovedError(moved)
            return sha
        finally:
            run_git(["worktree", "remove", "--force", str(worktree)], repo)


def _follow(repo: Path, branch: str, sha: str, old: str) -> None:
    """Move the local branch to the pushed ``sha``, if it can."""
    try:
        moved = advance(repo, branch, sha, old)
    except GitError as exc:
        logger.info("pushed, but the checkout can't follow yet", extra={"error": str(exc)})
        return
    if not moved:
        logger.info("pushed, but the local branch moved", extra={"branch": branch})


def _check_links(worktree: Path, path: str) -> None:
    """Refuse a ``path`` with a link anywhere in it, before a folder is made behind it."""
    target = worktree / path
    for part in [*reversed(PurePosixPath(path).parents[:-1]), PurePosixPath(path)]:
        found = worktree / part
        if found.is_symlink() or os.path.isjunction(found):
            if found != target:
                raise GitError(f"{path} leaves the repository through a symlink")
            raise GitError(f"{path} is a symlink")

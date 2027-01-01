"""A temporary worktree of one commit, outside the user's checkout and every ticket's: for
checking the stack commands (``creation/checks.py``) and for a bug's tests on the code without
its fix (``runloop/bug_proof.py``)."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from spoolhq.services.git.remove import remove_path
from spoolhq.services.git.runner import GitError, run_git

logger = logging.getLogger(__name__)

CHECKS_WORKTREE, PROOF_WORKTREE = "T00", "T000"
"""The folders under ``<worktrees>/<project>``: shaped like ticket ids that are never assigned
(numbers start at T01), so the T08 startup cleanup removes one a crashed daemon left behind."""
TEMPORARY_WORKTREES = (CHECKS_WORKTREE, PROOF_WORKTREE)


def _remove_worktree(repo: Path, path: Path) -> None:
    run_git(["worktree", "remove", "--force", str(path)], repo)
    if path.exists() or path.is_symlink():
        remove_path(path)
    run_git(["worktree", "prune"], repo)


@contextmanager
def detached_worktree(repo: Path, path: Path, commit: str) -> Iterator[Path]:
    """A detached worktree of ``commit`` at ``path``, removed when the block ends, whatever
    happens (a leftover from a crash is removed first)."""
    _remove_worktree(repo, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        added = ["worktree", "add", "--detach", "--quiet", str(path), commit]
        run_git(added, repo).check()
        yield path
    finally:
        try:
            _remove_worktree(repo, path)
            if path.parent.is_dir() and not any(path.parent.iterdir()):
                path.parent.rmdir()
        except (GitError, OSError):
            logger.warning("couldn't remove a temporary worktree", extra={"path": str(path)})

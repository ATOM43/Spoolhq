"""A temporary worktree of one commit, outside the user's checkout and every ticket's: for
checking the stack commands (``creation/checks.py``) and for a bug's tests on the code without
its fix (``runloop/bug_proof.py``)."""

import logging
import sys
import time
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
RELEASE_WAIT_S, RETRY_S = 5.0, 0.1
"""Windows may release the folder of a process only a moment after the process was stopped."""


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
        give_up = time.monotonic() + RELEASE_WAIT_S
        while True:
            try:
                _remove_worktree(repo, path)
                if path.parent.is_dir() and not any(path.parent.iterdir()):
                    path.parent.rmdir()
                break
            except (GitError, OSError):
                if sys.platform != "win32" or time.monotonic() >= give_up:
                    extra = {"path": str(path)}
                    logger.warning("couldn't remove a temporary worktree", extra=extra)
                    break
                time.sleep(RETRY_S)

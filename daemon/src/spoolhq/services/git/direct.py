"""SpoolHQ's own commits to the default branch, made by code and not by an agent.

The file is written and committed in a throwaway detached worktree, then the branch is
moved with ``advance`` (``merge --ff-only`` when it is checked out, so the user's
checkout follows; ``update-ref`` otherwise). The main checkout is never written to.
"""

import tempfile
from pathlib import Path

from spoolhq.services.git.integrate import advance, ensure_main_ready
from spoolhq.services.git.integrate import commit as commit_staged
from spoolhq.services.git.repo import branch_sha
from spoolhq.services.git.runner import GitError, run_git


def commit_file(repo: Path, branch: str, path: str, data: bytes, message: str) -> str | None:
    """Commit ``data`` at the repo-relative POSIX ``path`` on ``branch``; the new commit,
    or ``None`` when the file already holds exactly ``data``.

    Raises GitError (a RepoNotReadyError for a dirty checkout of ``branch``) and refuses a
    path that leaves the repository through a symlink.
    """
    old = branch_sha(repo, branch)
    if old is None:
        raise GitError(f"no branch {branch!r} in {repo}")
    ensure_main_ready(repo, branch)
    with tempfile.TemporaryDirectory(prefix="spoolhq-commit-", ignore_cleanup_errors=True) as tmp:
        worktree = Path(tmp) / "wt"
        run_git(["worktree", "add", "--detach", "--quiet", str(worktree), old], repo).check()
        try:
            target = worktree / path
            target.parent.mkdir(parents=True, exist_ok=True)
            root = worktree.resolve()
            if root not in target.parent.resolve().parents and target.parent.resolve() != root:
                raise GitError(f"{path} leaves the repository through a symlink")
            if target.is_symlink():
                raise GitError(f"{path} is a symlink")
            target.write_bytes(data)
            run_git(["add", "--", path], worktree).check()
            if run_git(["diff", "--cached", "--quiet"], worktree).returncode == 0:
                return None
            sha = commit_staged(worktree, message)
            if not advance(repo, branch, sha, old):
                raise GitError(f"{branch} moved while SpoolHQ was committing {path}; try again")
            return sha
        finally:
            run_git(["worktree", "remove", "--force", str(worktree)], repo)

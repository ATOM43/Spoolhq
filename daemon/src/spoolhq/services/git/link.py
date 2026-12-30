"""What ties a worktree to its repository: the common git folder, and the worktree's own
``.git`` file that leads there (T132).

An agent that replaced ``.git`` would choose the repository, and with it the config, that
SpoolHQ's next git command runs with. So the common folder is always asked of the main
repository, and the file is read as a file, never followed.
"""

import os
import stat
from pathlib import Path

from spoolhq.services.git.runner import GitError, common_dir
from spoolhq.services.git.worktrees import same_path

_PREFIX = "gitdir: "
_MAX_BYTES = 64 * 1024


class WorktreeLinkError(GitError):
    """A worktree's ``.git`` isn't the file git wrote for it."""


def git_folder(repo: Path) -> Path:
    """``repo``'s common git folder, absolute and with links resolved. GitError without one."""
    found = common_dir(repo)
    if not (found / "HEAD").is_file() or not (found / "objects").is_dir():
        raise GitError(f"cannot find the git folder of {repo}")
    return found


def worktree_link(repo: Path, worktree: Path) -> bytes:
    """The content of ``worktree``'s ``.git`` file, once it leads to the folder ``repo``
    keeps for this worktree. Runs no git command in ``worktree``."""
    link, content = worktree / ".git", _read(worktree)
    try:  # strict UTF-8 on Windows; realpath, unlike resolve(), takes a link to itself
        text = os.fsdecode(content).rstrip("\r\n")
        target = Path(os.path.realpath(worktree / text.removeprefix(_PREFIX)))
    except ValueError:  # no path at all
        text, target = "", worktree
    if text.startswith(_PREFIX) and same_path(target.parent, git_folder(repo) / "worktrees"):
        try:
            back = (target / "gitdir").read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            back = ""
        if back and same_path(target / back, link):
            return content
    raise WorktreeLinkError(f"{link} doesn't lead to the folder {repo} keeps for this worktree")


def check_link(worktree: Path, before: bytes) -> None:
    """WorktreeLinkError unless ``.git`` is still a regular file with the content ``before``."""
    if _read(worktree) != before:
        raise WorktreeLinkError(f"{worktree / '.git'} has other content than before")


def _read(worktree: Path) -> bytes:
    link = worktree / ".git"
    try:
        if not stat.S_ISREG(os.lstat(link).st_mode):
            raise WorktreeLinkError(f"{link} is no longer a regular file")
        with link.open("rb") as file:
            return file.read(_MAX_BYTES)
    except OSError as exc:
        raise WorktreeLinkError(f"cannot read {link}: {exc.strerror or exc}") from exc

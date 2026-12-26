"""The deletion itself. Every step goes on past what can't be deleted and names it."""

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from spoolhq.services.deletion.report import (
    Folders,
    folder_problem,
    is_link,
    is_shared,
    own_kept,
    ticket_worktrees,
)
from spoolhq.services.gates import gate_cache
from spoolhq.services.git import (
    GitError,
    WorktreeManager,
    delete_tree,
    delete_worktrees,
    drop_refs,
)
from spoolhq.services.projects import (
    ProjectError,
    edit_lock,
    load_project,
    project_dir,
    project_repo,
)
from spoolhq.services.projects.model import SLUG_RE

logger = logging.getLogger(__name__)

_HIDDEN_RE = re.compile(rf"\.({SLUG_RE.pattern})\.[0-9a-f]{{8}}\.deleted")


@dataclass
class Deleted:
    deleted: list[str] = field(default_factory=list)
    """Each path, and ``branch <name>`` for each of SpoolHQ's branches in the repository, and
    each ref of kept work."""
    left: list[str] = field(default_factory=list)
    """What couldn't be deleted and is still there."""

    def tree(self, path: Path, label: Path | None = None) -> None:
        """Delete ``path`` if it exists; it is reported as ``label``."""
        if not (path.exists() or path.is_symlink()):
            return
        left = delete_tree(path)
        self.left += map(str, left)
        if not left:
            self.deleted.append(str(label or path))


def _worktrees(name: str, repo: Path | None, folders: Folders, outcome: Deleted) -> None:
    root = folders.worktrees_dir / name
    if is_link(root):
        return  # not SpoolHQ's: `_caches` lists it as left
    try:
        branch = load_project(name, projects_dir=folders.projects_dir).default_branch
    except ProjectError:
        branch = "main"
    if repo is not None and repo.is_dir():
        try:
            shared = is_shared(name, repo, folders)
            outcome.deleted += drop_refs(repo, own_kept(name, repo, folders))
            deleted, left = delete_worktrees(
                WorktreeManager(repo, name, branch, folders.worktrees_dir), all_branches=not shared
            )
            outcome.deleted += deleted
            outcome.left += left
        except (GitError, OSError) as exc:  # not a repository any more
            logger.warning(
                "cannot read the project's worktrees", extra={"project": name, "error": str(exc)}
            )
    for path in ticket_worktrees(name, folders):  # what git doesn't know, or no repository
        if not any(Path(left).is_relative_to(path) for left in outcome.left):
            outcome.tree(path)


def _caches(name: str, folders: Folders, outcome: Deleted) -> None:
    """The gate cache, and the worktrees folder once it is empty."""
    outcome.tree(gate_cache(name))
    root = folders.worktrees_dir / name
    if is_link(root):  # not SpoolHQ's; on Windows rmdir would remove it
        outcome.left.append(str(root))
        return
    if not root.exists():
        return
    try:
        root.rmdir()
        outcome.deleted.append(str(root))
    except OSError:
        if not any(Path(left).is_relative_to(root) for left in outcome.left):
            outcome.left.append(str(root))


def delete_project(
    name: str, folders: Folders, *, delete_repo: bool, close: Callable[[], None]
) -> Deleted:
    """Delete ``name``. The caller made sure that nothing works on it and, for
    ``delete_repo``, that ``check_repo`` passed; ``close`` closes its run log."""
    outcome = Deleted()
    workspace = project_dir(name, folders.projects_dir)
    repo = project_repo(name, projects_dir=folders.projects_dir)
    _worktrees(name, repo, folders, outcome)
    close()
    hidden = folders.projects_dir / f".{name}.{uuid.uuid4().hex[:8]}.deleted"
    with edit_lock(workspace):  # no edit is half written
        try:
            workspace.rename(hidden)
        except OSError as exc:
            logger.warning(
                "cannot rename the workspace", extra={"project": name, "error": str(exc)}
            )
            hidden = workspace
    outcome.tree(hidden, workspace)
    _caches(name, folders, outcome)
    if delete_repo and repo is not None:
        # Asked again: a project made meanwhile may use it, or a link be in its place.
        if problem := folder_problem(name, repo, folders):
            logger.warning("kept the repository", extra={"project": name, "error": problem})
            outcome.left.append(str(repo))
        else:
            outcome.tree(repo.resolve())
    logger.info(
        "deleted a project",
        extra={"project": name, "deleted": outcome.deleted, "left": outcome.left},
    )
    return outcome


def delete_leftovers(folders: Folders) -> None:
    """Finish deletions a stopped daemon left behind: hidden workspaces, and the caches of
    a project whose name isn't used again. Call it before any project is opened."""
    if not folders.projects_dir.is_dir():
        return
    for path in sorted(folders.projects_dir.iterdir()):
        match = _HIDDEN_RE.fullmatch(path.name)
        if match is None:
            continue
        outcome = Deleted()
        if not (folders.projects_dir / match[1]).exists():
            _caches(match[1], folders, outcome)
        outcome.tree(path)
        logger.warning(
            "finished deleting a project",
            extra={"project": match[1], "deleted": outcome.deleted, "left": outcome.left},
        )

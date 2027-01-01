"""What deleting a project would remove, and whether its repository may go too."""

import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import spoolhq
from spoolhq.core.ids import TICKET_ID_RE
from spoolhq.services.git import (
    KEPT_PREFIX,
    TEMPORARY_WORKTREES,
    GitError,
    kept_refs,
    run_git,
    status_entries,
)
from spoolhq.services.git.remote import REMOTE_REF_PREFIX
from spoolhq.services.git.runner import common_dir
from spoolhq.services.projects import (
    ProjectError,
    list_workspaces,
    load_project,
    project_repo,
    run_data_dir,
)
from spoolhq.services.runs import RunLog, RunLogError, recorded_kept
from spoolhq.services.tickets import list_tickets


class DeletionRefused(Exception):
    """Nothing was deleted; the message says why. ``field`` is the request field at fault."""

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class Folders:
    projects_dir: Path
    worktrees_dir: Path
    home: Path
    """The SpoolHQ home."""


@dataclass(frozen=True)
class DeletionReport:
    name: str
    workspace: Path
    repo: Path | None
    """None when ``project.yaml`` doesn't say."""
    tickets: int
    worktrees: int
    """Tickets with a worktree: work that isn't merged."""
    kept: int
    """Cancelled or discarded runs it kept in the repository (T131); they go too."""
    repo_problem: str | None
    """Why the repository can't be deleted; None when it may."""
    uncommitted: int | None = None
    """Uncommitted and untracked files (a new folder counts once); None if unknown."""
    has_remote: bool = False
    unpushed: int | None = None
    """Commits no remote is known to have; None without a remote or if unknown."""


def is_link(path: Path) -> bool:
    """A symlink, or its Windows sibling, a junction: what is behind it isn't SpoolHQ's."""
    return path.is_symlink() or path.is_junction()


def within(inner: Path, outer: Path) -> bool:
    """Whether ``inner`` is ``outer`` or inside it, on the disk: links are resolved, and
    another spelling of a folder (letter case, a bind mount) is the same folder."""
    real, target = inner.resolve(), outer.resolve()
    return any(
        folder == target
        or (os.path.exists(folder) and os.path.exists(target) and folder.samefile(target))
        for folder in (real, *real.parents)
    )


def other_repos(name: str, folders: Folders) -> dict[str, Path | None]:
    """Every other project's repository folder; None when its ``project.yaml`` won't say."""
    return {
        path.name: project_repo(path.name, projects_dir=folders.projects_dir)
        for path in list_workspaces(folders.projects_dir)
        if path.name != name
    }


def _run_log_problem(workspace: Path) -> str | None:
    try:
        RunLog.open_read_only(workspace).close()
    except FileNotFoundError:
        return None  # nothing ran yet
    except (RunLogError, sqlite3.Error, OSError) as exc:
        return f"The run log can't be read: {exc}"
    return None


def repo_problem(name: str, folders: Folders) -> str | None:
    """Why ``name``'s repository may not be deleted, or None. See ``check_repo``."""
    try:
        repo = load_project(name, projects_dir=folders.projects_dir).repo_path
    except ProjectError as exc:
        return f"The project's settings have a problem: {str(exc).splitlines()[0]}"
    if problem := _run_log_problem(run_data_dir(name, folders.projects_dir)):
        return problem
    return folder_problem(name, repo, folders)


def folder_problem(name: str, repo: Path, folders: Folders) -> str | None:
    """The rules about the folder itself and who else uses it."""
    if is_link(repo):
        return "The repository folder is a symlink"
    try:
        real = repo.resolve(strict=True)
        top = run_git(["rev-parse", "--show-toplevel"], real).check().stdout.rstrip("\n")
    except (GitError, OSError) as exc:
        return f"git can't read the repository: {exc}"
    if not Path(top).samefile(real):
        return f"The folder is only a part of the repository at {top}"
    git = real / ".git"
    if git.is_symlink() or not git.is_dir():
        return "The repository's git data is in another folder"
    if real == Path(real.anchor):
        return "The folder is the root of the disk"
    kept = {
        "your home folder": Path.home(),
        "SpoolHQ's home folder": folders.home,
        "the projects folder": folders.projects_dir,
        "the worktrees folder": folders.worktrees_dir,
        "the SpoolHQ that is running": Path(spoolhq.__file__),
    }
    for label, path in kept.items():
        if within(path, real):
            return f"The folder is or contains {label}"
    own = (folders.home, folders.projects_dir, folders.worktrees_dir)
    if any(within(real, folder) for folder in own):
        return "The folder is inside SpoolHQ's own folders"
    for other, used in other_repos(name, folders).items():
        if used is None:
            return f"The settings of project {other} can't be read, so it may use this folder"
        if within(used, real) or within(real, used) or within(common_dir(used), real):
            return f"Project {other} uses this folder too"
    return None


def check_repo(name: str, folders: Folders, confirm_name: str | None) -> None:
    """DeletionRefused unless the repository may go and ``confirm_name`` is the name."""
    if problem := repo_problem(name, folders):
        raise DeletionRefused(f"The repository can't be deleted: {problem}", "delete_repo")
    if confirm_name != name:
        raise DeletionRefused("Type the project's name to delete its repository", "confirm_name")


def ticket_worktrees(name: str, folders: Folders) -> list[Path]:
    root = folders.worktrees_dir / name
    if is_link(root) or not root.is_dir():
        return []
    return [path for path in root.iterdir() if TICKET_ID_RE.fullmatch(path.name)]


def _git_state(name: str, repo: Path, folders: Folders) -> tuple[int | None, bool, int | None]:
    try:
        uncommitted = len(status_entries(repo))
        has_remote = bool(run_git(["remote"], repo).check().stdout.strip())
        try:
            project = load_project(name, projects_dir=folders.projects_dir)
            has_remote = has_remote or project.git.remote is not None
        except ProjectError:
            pass
        if not has_remote:
            return uncommitted, False, None
        # SpoolHQ fetches by URL into refs of its own, which count as the remote's.
        known = ["--not", "--remotes", f"--glob={REMOTE_REF_PREFIX}*"]
        count = (
            run_git(["rev-list", "--count", f"--exclude={KEPT_PREFIX}*", "--all", *known], repo)
            .check()
            .stdout
        )
        return uncommitted, True, int(count)
    except GitError:
        return None, False, None


def is_shared(name: str, repo: Path, folders: Folders) -> bool:
    """Whether another project uses the repository, or may."""
    others = other_repos(name, folders).values()
    return any(other is None or common_dir(other) == common_dir(repo) for other in others)


def own_kept(name: str, repo: Path | None, folders: Folders) -> dict[str, str]:
    """The refs that keep this project's cancelled work (T131), with their commits. In a
    repository that others use too, only those its run log names."""
    if repo is None or not repo.is_dir():
        return {}
    try:
        there = kept_refs(repo)
        if not there or not is_shared(name, repo, folders):
            return there
        log = RunLog.open_read_only(run_data_dir(name, folders.projects_dir))
        try:
            return {w.ref: w.commit for w in recorded_kept(log) if there.get(w.ref) == w.commit}
        finally:
            log.close()
    except (GitError, RunLogError, sqlite3.Error, OSError):
        return {}


def report(name: str, folders: Folders) -> DeletionReport:
    """What deleting ``name`` would remove; changes nothing."""
    listing = list_tickets(name, projects_dir=folders.projects_dir)
    repo = project_repo(name, projects_dir=folders.projects_dir)
    found = ticket_worktrees(name, folders)
    trees = [path for path in found if path.name not in TEMPORARY_WORKTREES]
    uncommitted, has_remote, unpushed = (
        _git_state(name, repo, folders) if repo is not None else (None, False, None)
    )
    return DeletionReport(
        name=name,
        workspace=run_data_dir(name, folders.projects_dir),
        repo=repo,
        tickets=len(listing.tickets) + len(listing.invalid),
        worktrees=len(trees),
        kept=len(own_kept(name, repo, folders)),
        repo_problem=repo_problem(name, folders),
        uncommitted=uncommitted,
        has_remote=has_remote,
        unpushed=unpushed,
    )

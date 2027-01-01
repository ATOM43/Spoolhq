"""What a folder is, for Open project: the next step depends on it (T140).

Looking changes nothing and runs nothing from the folder, not even a filter that its git
config names (``services.git.only_reading``). Its texts are untrusted.
"""

import re
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from typing import Literal

from spoolhq.core.ids import MAX_SLUG_LENGTH, slugify
from spoolhq.services.creation.inspect import RepoInspection, inspect_repo, origin_of
from spoolhq.services.creation.request import (
    CreationError,
    current_branch,
    has_plan,
    safe_path,
)
from spoolhq.services.git import GitError, has_commit, only_reading, repo_root, status_entries
from spoolhq.services.projects import (
    ProjectError,
    is_name_taken,
    list_workspaces,
    project_repo,
    run_data_dir,
)
from spoolhq.services.projects.plan import Plan, RepoPlace
from spoolhq.services.projects.two_files import shared_problems
from spoolhq.services.tickets import TicketError, tickets_of

Kind = Literal["new", "project", "plan", "code", "no_git", "inside"]


@dataclass(frozen=True)
class FoundPlan:
    branch: str
    tickets: int
    done: int
    problem: str | None
    """Why it can't be opened."""
    dirty: list[str]
    """Uncommitted changes, which opening leaves alone, as in ``RepoInspection``."""
    origin: str | None
    origin_push_blocked: bool
    """Both as in ``RepoInspection``."""


@dataclass(frozen=True)
class Folder:
    kind: Kind
    path: str
    """The folder, resolved."""
    name: str
    """A free project name, made from the folder's."""
    projects: list[str] = field(default_factory=list)
    """For ``project``: every project on this folder."""
    plan: FoundPlan | None = None
    code: RepoInspection | None = None
    root: str | None = None
    """For ``inside``: the repository this folder is a part of."""


def free_name(folder: str, projects_dir: Path) -> str:
    """``My App`` → ``my-app``, or ``my-app-2`` when that is taken."""
    slug = re.sub(r"^[^a-z]+", "", slugify(folder)) or "project"
    for number in count(1):
        end = "" if number == 1 else f"-{number}"
        name = slug[: MAX_SLUG_LENGTH - len(end)].rstrip("-") + end
        if not is_name_taken(name, projects_dir):
            return name
    raise AssertionError  # count never ends


def projects_on(folder: Path, projects_dir: Path) -> list[str]:
    """The projects whose repository is this very folder on disk, however it is spelled."""

    def same(name: str) -> bool:
        repo = project_repo(name, projects_dir=projects_dir)
        try:
            return repo is not None and repo.samefile(folder)
        except OSError:  # it is gone
            return False

    return [path.name for path in list_workspaces(projects_dir) if same(path.name)]


def look_at(raw_path: str, *, projects_dir: Path, own_folders: list[Path]) -> Folder:
    """What the folder at ``raw_path`` is. CreationError (field ``repo_path``) for a path that
    ``check_request`` would refuse, and for a repository that git can't work with."""
    folder = safe_path(raw_path, own_folders)
    name = free_name(folder.name, projects_dir)
    try:
        if not folder.exists():
            return Folder("new", str(folder), name)
        if not folder.is_dir():
            raise CreationError("repo_path", "Not a folder")
        if not any(folder.iterdir()):
            return Folder("new", str(folder), name)
        if names := projects_on(folder, projects_dir):
            return Folder("project", str(folder), name, projects=names)
        with only_reading(folder):
            return _repository(folder, name, projects_dir, own_folders)
    except OSError as exc:
        raise CreationError("repo_path", "The folder can't be read") from exc
    except GitError as exc:
        raise CreationError("repo_path", f"git can't work with this folder: {exc}") from exc


def _repository(folder: Path, name: str, projects_dir: Path, own: list[Path]) -> Folder:
    root = repo_root(folder)
    if root is not None and not root.samefile(folder):
        try:
            safe_path(str(root), own)
        except CreationError:  # such as a repository of the whole home folder
            root = None
        else:
            return Folder("inside", str(folder), name, root=str(root))
    if root is None or not has_commit(folder):
        return Folder("no_git", str(folder), name)
    if has_plan(folder):
        return Folder("plan", str(folder), name, plan=_plan(folder, name, projects_dir))
    return Folder("code", str(folder), name, code=inspect_repo(str(folder), own_folders=own))


def _plan(repo: Path, name: str, projects_dir: Path) -> FoundPlan:
    branch = current_branch(repo)
    # No project has this name, so there is nothing on this machine to read with it.
    plan = Plan(run_data_dir(name, projects_dir), RepoPlace(repo, branch))
    problems = shared_problems(name, plan)
    statuses: list[str] = []
    try:
        statuses = [ticket.meta.status for ticket in tickets_of(plan).tickets]
    except (ProjectError, TicketError) as exc:
        problems = problems or [str(exc)]
    problem, done = "\n".join(problems) or None, statuses.count("done")
    dirty = status_entries(repo)
    return FoundPlan(branch, len(statuses), done, problem, dirty, *origin_of(repo))

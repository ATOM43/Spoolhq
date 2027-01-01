"""What a new project is made from, and every check made before a creation job starts.

The repo path comes from the desktop app's webview, so it is untrusted: it is resolved
and refused when it is the disk root, the home folder, inside SpoolHQ's own folders or
a symlink. Templates are only the built-in names, since a Copier template can run code;
``spool init`` (the user at a terminal) may also pass ``Local`` options: a template from
a folder or git URL, its ref, and the new repo's branch.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from spoolhq.core.config import AgentDefaults
from spoolhq.services.gates import GATE_NAMES, check_gate_command
from spoolhq.services.git import (
    GitError,
    PushBlockedError,
    check_push,
    github_repo,
    has_branches,
    has_local_branch,
    is_branch_name,
    is_work_tree,
    only_reading,
    repo_root,
    run_git,
)
from spoolhq.services.projects import Agents, ProjectError, is_name_taken
from spoolhq.services.projects.committed import read_committed
from spoolhq.services.projects.errors import FILE_NAME
from spoolhq.services.projects.model import check_github_url
from spoolhq.services.projects.open_move import Place
from spoolhq.services.templates import builtin_names

NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
NAME_RULE = "Use lowercase letters, digits and hyphens, starting with a letter"

Source = Literal["template", "existing", "empty", "plan"]
MergePreset = Literal["direct_unless_risky", "always_pr", "always_direct"]
MERGE_PRESETS: dict[str, dict[str, Any]] = {
    # The model's defaults: diff size, protected paths, review_required and needs_human.
    "direct_unless_risky": {},
    # "**" matches every path, so every ticket needs a person (a PR with a remote).
    "always_pr": {"protected_paths": ["**"]},
    # Diff size (at its maximum) and protected paths off; review_required and a
    # reviewer's needs_human still apply.
    "always_direct": {"max_diff_lines": 100_000, "protected_paths": []},
}
"""Each preset as ``project.yaml``'s ``merge_policy`` (DECISIONS 339)."""


class StackCommands(BaseModel):
    model_config = ConfigDict(extra="forbid")

    install: str | None = Field(default=None, max_length=4096)
    lint: str | None = Field(default=None, max_length=4096)
    test: str | None = Field(default=None, max_length=4096)


class CreateProject(BaseModel):
    """``POST /api/projects`` and ``spool init``: a new project and where its repo comes from."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=64)
    """``^[a-z][a-z0-9-]{0,39}$``."""
    source: Source
    repo_path: str = Field(min_length=1, max_length=4096)
    """Absolute. ``existing``, ``plan``: a git repository with a commit, for ``plan`` with a
    SpoolHQ plan on its checked-out branch; otherwise a new or empty folder."""
    template: str | None = Field(default=None, max_length=200)
    """For ``template`` only: a name from ``GET /api/templates``."""
    commands: StackCommands = Field(default_factory=StackCommands)
    """Each one required for ``template``, optional for ``existing`` and ``empty``; none for
    ``plan``."""
    git_remote: str | None = Field(default=None, max_length=2048)
    merge_preset: MergePreset = "direct_unless_risky"
    clickup_list_id: str | None = Field(default=None, max_length=200)
    plan: Place = "repository"
    """Where the plan goes. ``source: plan`` takes none: it is in the repository."""


HAS_PLAN = "This repository has a SpoolHQ plan. Open it with that plan instead."
NO_PLAN = "The checked-out branch has no SpoolHQ plan"
PLAN_SETS_IT = "The repository's SpoolHQ plan sets that"
HAS_COMMITS = "This GitHub repository already has commits. Clone it and open the folder instead."
NOT_REACHED = (
    "{repo} can't be reached. Create it on GitHub first, or check the address, your "
    "connection and your access"
)


class CreationError(Exception):
    """The request is refused before any job starts; ``field`` is the request field."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


@dataclass(frozen=True)
class Local:
    """What only ``spool init`` may ask for; the API never builds one (DECISIONS 345)."""

    template_ref: str | None = None
    """A git template's branch, tag or commit."""
    branch: str | None = None
    """A template or empty repo's first branch (default ``main``)."""


@dataclass(frozen=True)
class Checked:
    """A request that passed every check."""

    request: CreateProject
    repo: Path
    """``repo_path``, resolved."""
    repo_existed: bool
    branch: str
    commands: dict[str, str]
    """The commands that are set, in gate order."""
    template_ref: str | None = None
    agents: AgentDefaults = field(default_factory=AgentDefaults)
    """The user's defaults, copied into the new project's ``agents`` (T130)."""

    def settings(self) -> dict[str, Any]:
        """The ``merge_policy`` and ``tracker`` settings the request asks for, and the
        user's default backend and model."""
        extra: dict[str, Any] = {}
        if self.agents.default_backend or self.agents.default_model:
            backend = self.agents.default_backend or Agents().default
            extra["agents"] = {"default": backend}
            if model := self.agents.default_model:
                extra["agents"]["backends"] = {backend: {"model": model}}
        if policy := MERGE_PRESETS[self.request.merge_preset]:
            extra["merge_policy"] = policy
        if self.request.clickup_list_id:
            extra["tracker"] = {"kind": "clickup", "list_id": self.request.clickup_list_id}
        return extra

    def delivery(self) -> str:
        """Where merged tickets go, in one line: the sentence the app shows by Create."""
        remote, branch = self.request.git_remote, self.branch
        if remote is None:
            return f"Nothing is pushed. Tickets merge into {branch} on this computer."
        where = f"{branch} on {github_repo(remote)}"
        return {
            "direct_unless_risky": f"Tickets are pushed to {where}. "
            "Risky ones open a pull request.",
            "always_direct": f"Tickets are pushed to {where}, whatever their size or files. "
            "Only ones that need your review open a pull request.",
            "always_pr": f"Every ticket opens a pull request against {where}. "
            f"SpoolHQ's plan, such as acceptance cases, is pushed straight to {branch}.",
        }[self.request.merge_preset]


def _check_nothing_shared(request: CreateProject) -> None:
    """A repository's plan brings the shared settings, so a request can't set them too."""
    given = {name: getattr(request, name) for name in ("template", "merge_preset", "plan")}
    given |= {f"commands.{gate}": getattr(request.commands, gate) for gate in GATE_NAMES}
    for name, value in given.items():
        if value is not None and name.partition(".")[0] in request.model_fields_set:
            raise CreationError(name, PLAN_SETS_IT)


def allowed_commands(commands: StackCommands) -> dict[str, str]:
    """The ones that are set, in gate order; CreationError names one that isn't allowed."""
    found: dict[str, str] = {}
    for gate in GATE_NAMES:
        if value := (getattr(commands, gate) or "").strip():
            try:
                found[gate] = check_gate_command(value)
            except ValueError as exc:
                raise CreationError(f"commands.{gate}", str(exc)) from exc
    return found


def _commands(request: CreateProject) -> dict[str, str]:
    commands = allowed_commands(request.commands)
    if request.source == "template":
        for gate in GATE_NAMES:
            if gate not in commands:
                raise CreationError(f"commands.{gate}", f"Set the {gate} command")
    return commands


def _refuse(message: str) -> CreationError:
    return CreationError("repo_path", message)


def safe_path(raw: str, own_folders: list[Path]) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        raise _refuse("Use an absolute path")
    if path.is_symlink():
        raise _refuse("The folder is a symlink; choose the folder it points to")
    repo = path.resolve()
    if repo == Path(repo.anchor):
        raise _refuse("Choose a folder, not the root of the disk")
    if repo == Path.home().resolve():
        raise _refuse("Choose a folder inside your home folder, not the home folder itself")
    if any(repo.is_relative_to(folder.expanduser().resolve()) for folder in own_folders):
        raise _refuse("Choose a folder outside SpoolHQ's own folders")
    return repo


def current_branch(repo: Path) -> str:
    result = run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], repo)
    branch = result.stdout.strip()
    if result.returncode != 0 or not branch:
        raise _refuse("Check out a branch first; HEAD is detached")
    if not has_local_branch(repo, branch):
        raise _refuse("The repository has no commits yet")
    return branch


def has_plan(repo: Path) -> bool:
    """Whether the checked-out branch's last commit has a SpoolHQ plan. Runs nothing of it."""
    try:
        with only_reading(repo):
            branch = current_branch(repo)
            plan = read_committed(repo, branch)
    except (CreationError, GitError, ProjectError):
        return False  # what is wrong with it, the other checks say
    return FILE_NAME in {*plan.files, *plan.refused} or "" in plan.refused


def _check_existing(repo: Path) -> str:
    if not repo.is_dir():
        raise _refuse("The folder doesn't exist")
    try:
        if not is_work_tree(repo):
            raise _refuse("Not a git repository")
        if (root := repo_root(repo)) is not None and not root.samefile(repo):
            raise _refuse(f"Choose the repository's own folder: {root}")
        return current_branch(repo)
    except GitError as exc:
        raise _refuse("git couldn't read the repository") from exc


def _check_new(repo: Path) -> bool:
    """Whether the (empty) folder exists already."""
    if not repo.exists():
        if not repo.parent.is_dir():
            raise _refuse("The parent folder doesn't exist")
        return False
    if not repo.is_dir():
        raise _refuse("Not a folder")
    if any(repo.iterdir()):
        raise _refuse("Choose a new or empty folder")
    return True


def _check_new_remote(repo: Path, url: str) -> None:
    """A new project's first commit is pushed, so the remote must be there, without a branch."""
    try:
        taken = has_branches(repo if repo.exists() else repo.parent, url)
    except GitError as exc:
        raise CreationError("git_remote", NOT_REACHED.format(repo=github_repo(url))) from exc
    if taken:
        raise CreationError("git_remote", HAS_COMMITS)


def _check_branch(branch: str, repo: Path) -> str:
    if not is_branch_name(repo.parent, branch):
        raise CreationError("branch", f"{branch!r} is not a valid branch name")
    return branch


def check_request(
    request: CreateProject,
    *,
    projects_dir: Path,
    worktrees_dir: Path,
    home: Path,
    local: Local | None = None,
    agents: AgentDefaults | None = None,
) -> Checked:
    """Every check, in field order; CreationError names the first field that fails.
    With ``local`` (``spool init`` only), ``template`` may also be a folder or git URL."""
    if not NAME_RE.fullmatch(request.name):
        raise CreationError("name", NAME_RULE)
    if is_name_taken(request.name, projects_dir):
        raise CreationError("name", "A project with this name already exists")
    if request.source == "plan":
        _check_nothing_shared(request)
    if request.source == "template":
        if local is None and request.template not in builtin_names():
            raise CreationError("template", "Choose one of the templates the app lists")
        if request.template is None or not request.template.strip():
            raise CreationError("template", "Choose a template")
    elif request.template is not None:
        raise CreationError("template", "Only a template project takes a template")
    if local is not None and local.template_ref is not None and request.source != "template":
        raise CreationError("template_ref", "Only a git template takes a ref")
    branch = local.branch if local is not None else None
    if branch is not None and request.source in ("existing", "plan"):
        raise CreationError("branch", "An existing repo uses its checked-out branch")
    repo = safe_path(request.repo_path, [projects_dir, worktrees_dir, home])
    if request.source == "existing":
        existed, branch = True, _check_existing(repo)
        if has_plan(repo):
            raise _refuse(HAS_PLAN)
    elif request.source == "plan":
        with only_reading(repo):
            existed, branch = True, _check_existing(repo)
            if not has_plan(repo):
                raise _refuse(NO_PLAN)
    else:
        existed = _check_new(repo)
        branch = "main" if branch is None else _check_branch(branch, repo)
    commands = _commands(request)
    if request.git_remote is not None:
        try:
            check_github_url(request.git_remote)
        except ValueError as exc:
            raise CreationError(
                "git_remote", "Use a GitHub URL like https://github.com/o/r"
            ) from exc
        if request.source in ("template", "empty"):
            _check_new_remote(repo, request.git_remote)
        else:
            try:
                check_push(repo, request.git_remote)
            except PushBlockedError as exc:
                raise CreationError("git_remote", str(exc)) from exc
            except GitError as exc:
                raise _refuse("git couldn't read the repository") from exc
    if request.clickup_list_id is not None and not request.clickup_list_id.strip():
        raise CreationError("clickup_list_id", "Enter the ClickUp list id")
    ref = local.template_ref if local is not None else None
    return Checked(request, repo, existed, branch, commands, ref, agents or AgentDefaults())

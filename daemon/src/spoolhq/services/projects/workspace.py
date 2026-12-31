"""Project workspaces: ``<projects_dir>/<name>/`` with ``project.yaml``, ``CONTEXT.md``,
``tickets/`` and ``runs/``.

Code-facing notes (``PROGRESS.md``, ``DECISIONS.md``, ``CLAUDE.md``) live in the
project's repository, not here, because agents read them alongside the code.
"""

import shutil
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from ruamel.yaml.comments import CommentedMap

from spoolhq.services.projects import two_files, yaml_io
from spoolhq.services.projects.change import change_plan
from spoolhq.services.projects.confirmed import check_confirmed
from spoolhq.services.projects.description import drop_mark
from spoolhq.services.projects.errors import (
    FILE_NAME,
    PlanStays,
    ProjectError,
    ProjectValidationError,
    format_errors,
)
from spoolhq.services.projects.folders import (
    CONTEXT_FILE,
    TEMPLATE_FILE,
    project_dir,
    run_data_dir,
)
from spoolhq.services.projects.model import (
    FOLDER_NAME_CONTEXT,
    SKIP_REPO_CONTEXT,
    Project,
)
from spoolhq.services.projects.open_move import check_not_moving
from spoolhq.services.projects.plan import (
    CONTEXT_TEMPLATE,
    Plan,
    RepoPlace,
    is_starter,
    plan_in,
    repo_folder,
)

WORKSPACE_DIRS = ("tickets", "runs")
REPO_NOTES = ("PROGRESS.md", "DECISIONS.md", "CLAUDE.md")
PLACEHOLDER_COMMANDS = {"install": "just install", "lint": "just lint", "test": "just test"}

YAML_HEADER = "SpoolHQ project settings. Reference: docs/project-yaml.md in the SpoolHQ repo."
COMMANDS_COMMENT = (
    "Placeholders: check that these install, lint and test your repo before the first run."
)
TEMPLATE_COMMANDS_COMMENT = "From the template's spoolhq-template.yaml."


@dataclass(frozen=True)
class InitResult:
    project: Project
    path: Path
    missing_notes: list[str]
    """Code-facing notes the repository does not have (SpoolHQ never writes them)."""


def _validate(
    data: Any, *, folder_name: str | None, prefix: str | None, check_repo: bool = True
) -> Project:
    if data is None:
        raise ProjectValidationError([f"{FILE_NAME}: the file is empty"])
    if not isinstance(data, Mapping):
        raise ProjectValidationError([f"{FILE_NAME}: expected a mapping of settings"])
    context: dict[str, Any] = {SKIP_REPO_CONTEXT: not check_repo}
    if folder_name is not None:
        context[FOLDER_NAME_CONTEXT] = folder_name
    try:
        return Project.model_validate(yaml_io.to_plain(data), context=context)
    except ValidationError as exc:
        raise ProjectValidationError(format_errors(exc, Project, prefix=prefix)) from exc


def parse_project(name: str, data: Any) -> Project:
    """Validate settings for the project ``name`` (ProjectValidationError listing every
    problem); fields not in ``data`` stay unset, so ``save_project`` leaves them out."""
    return _validate(data, folder_name=name, prefix=FILE_NAME)


def _load(name: str, projects_dir: Path) -> tuple[Project, Plan]:
    folder = project_dir(name, projects_dir)
    if not folder.is_dir():
        raise ProjectError(f"no project {name!r} in {projects_dir}")
    data = yaml_io.read(folder / FILE_NAME)
    plan = plan_in(folder)
    if plan.in_repository:
        return two_files.load(name, yaml_io.to_plain(data), plan), plan
    return _validate(data, folder_name=name, prefix=FILE_NAME), plan


def settings_to_run(name: str, *, projects_dir: Path) -> Project:
    """``load_project`` for running something of the project: a command, a gate or an agent.
    The only way to get settings for that. NotConfirmed while the user hasn't confirmed what
    these settings, from the same commit, say, and MoveOpen while the plan is half moved."""
    check_not_moving(name, run_data_dir(name, projects_dir))
    project, plan = _load(name, projects_dir)
    check_confirmed(name, plan)
    return project


def load_project(name: str, *, projects_dir: Path) -> Project:
    """Load and validate ``<projects_dir>/<name>/project.yaml``.

    Raises ProjectValidationError listing every problem, or ProjectError when the
    project or its file cannot be read. To run something, use ``settings_to_run``.
    """
    return _load(name, projects_dir)[0]


def project_repo(name: str, *, projects_dir: Path) -> Path | None:
    """The repository folder ``project.yaml`` names, whatever is wrong with its other
    settings or with the folder; None if the file doesn't say."""
    try:
        return repo_folder(yaml_io.read(project_dir(name, projects_dir) / FILE_NAME))
    except ProjectError:
        return None


def save_project(project: Project, *, projects_dir: Path) -> Path:
    """Write ``project`` to its ``project.yaml``, keeping the user's comments.

    Only values that changed are rewritten; settings the user left out stay out. With the
    plan in the repository a changed shared setting is a commit there, made first: when it
    fails, nothing is saved. Where the plan is never changes here (PlanStays).
    """
    folder = project_dir(project.name, projects_dir)
    if not folder.is_dir():
        raise ProjectError(f"no project {project.name!r} in {projects_dir}")
    # model_copy(update=...) skips validation, so check the values before writing them.
    _validate(project.model_dump(), folder_name=project.name, prefix=FILE_NAME)

    plan = plan_in(folder)
    if plan.in_repository != (project.plan == "repository"):
        raise PlanStays(project.name, project.plan)
    data = project.model_dump(mode="json", exclude_unset=True)
    shared: dict[str, bytes] = {}
    if plan.in_repository:
        data = two_files.local_part(project)
        shared = two_files.shared_change(project, plan)
    path = folder / FILE_NAME
    doc = yaml_io.read(path) if path.exists() else None
    if not isinstance(doc, CommentedMap):
        doc = CommentedMap()
    yaml_io.merge(doc, data)
    text = yaml_io.dump(doc)
    if shared:
        message = "docs: edit the shared settings"
        change_plan(project.name, plan, shared, message, remote=project.git.remote)
    yaml_io.write_atomic(path, text)
    return path


def save_spec(name: str, text: str, *, projects_dir: Path) -> None:
    """Write the spec: with one in the repository as a commit there, else on this machine. An
    empty one is no description of the code any more."""
    plan = plan_in(project_dir(name, projects_dir))
    if not plan.in_repository or plan.spec_is_draft:
        plan.write_spec(text)
    else:
        remote = load_project(name, projects_dir=projects_dir).git.remote
        files = {CONTEXT_FILE: text.encode("utf-8")}
        change_plan(name, plan, files, "docs: edit the spec", remote=remote)
    if is_starter(text, name):
        drop_mark(plan.run_data)


def template_description(name: str, *, projects_dir: Path) -> str | None:
    """The plan's ``TEMPLATE.md`` (the applied template's description), if any."""
    folder = project_dir(name, projects_dir)
    if (committed := plan_in(folder).committed) is not None:
        text = committed.read(TEMPLATE_FILE)
        return None if text is None else text.decode("utf-8")
    path = folder / TEMPLATE_FILE
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise ProjectError(f"cannot read {path}: {exc}") from exc


def _initial_yaml(project: Project) -> str:
    unset = {"plan"} - project.model_fields_set  # written only when it is set
    doc = yaml_io.to_node(project.model_dump(mode="json", exclude_none=True, exclude=unset))
    doc.yaml_set_start_comment(YAML_HEADER)
    commands = project.commands.model_dump(exclude_none=True)
    if not commands:
        del doc["commands"]
    elif project.template:
        doc.yaml_set_comment_before_after_key("commands", before=TEMPLATE_COMMANDS_COMMENT)
    elif commands == PLACEHOLDER_COMMANDS:
        doc.yaml_set_comment_before_after_key("commands", before=COMMANDS_COMMENT)
    return yaml_io.dump(doc)


def _populate(folder: Path, project: Project, description: str | None) -> None:
    (folder / FILE_NAME).write_text(_initial_yaml(project), encoding="utf-8", newline="\n")
    (folder / CONTEXT_FILE).write_text(
        CONTEXT_TEMPLATE.format(name=project.name), encoding="utf-8", newline="\n"
    )
    if description is not None:
        (folder / TEMPLATE_FILE).write_text(description, encoding="utf-8", newline="\n")
    for name in WORKSPACE_DIRS:
        (folder / name).mkdir()


def init_project(
    name: str,
    repo: Path,
    *,
    projects_dir: Path,
    branch: str = "main",
    remote: str | None = None,
    commands: Mapping[str, str | None] | None = None,
    template: Mapping[str, str | None] | None = None,
    template_description: str | None = None,
    extra: Mapping[str, Any] | None = None,
    check_repo: bool = True,
) -> InitResult:
    """Create the workspace for a new project on an existing git repository.

    ``commands`` default to the ``just`` placeholders; ``template`` (``name``,
    ``source``, ``ref``) and its description are set by ``spool init --template``.
    The name, repo, branch and remote are checked first; nothing is created if any is
    invalid. The workspace is built in a temp folder next to the target and renamed
    into place, so a failure leaves nothing behind. The repository is never modified.
    ``extra`` adds settings (``merge_policy``, ``tracker``); ``check_repo=False`` skips
    the repository checks, for the creation job that makes the repo afterwards.
    """
    data: dict[str, Any] = {
        "name": name,
        "repo": str(repo.expanduser().resolve()),
        "default_branch": branch,
        "commands": {
            key: value
            for key, value in (commands if commands is not None else PLACEHOLDER_COMMANDS).items()
            if value
        },
    }
    if template is not None:
        data["template"] = {key: value for key, value in template.items() if value is not None}
    if remote is not None:
        data["git"] = {"remote": remote}
    data.update(extra or {})
    project = _validate(data, folder_name=None, prefix=None, check_repo=check_repo)
    target = _create(project, projects_dir, partial(_populate, description=template_description))
    missing = [note for note in REPO_NOTES if not (project.repo_path / note).exists()]
    return InitResult(project=project, path=target, missing_notes=missing)


def open_repository(
    name: str,
    repo: Path,
    *,
    projects_dir: Path,
    branch: str,
    remote: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> Path:
    """The workspace of a new project whose plan is in ``repo`` already: only local settings,
    ``extra`` too. ProjectError, with nothing created, when the plan doesn't load. Nothing
    runs, and nothing may before the user confirms the commands."""
    data = {"name": name, "repo": str(repo), "default_branch": branch, "plan": "repository"}
    local: dict[str, Any] = {**data, **(extra or {})}
    if remote is not None:
        local["git"] = {"remote": remote}
    plan = Plan(project_dir(name, projects_dir), RepoPlace(repo, branch))
    project = two_files.load(name, local, plan)

    def populate(folder: Path, _: Project) -> None:
        doc = yaml_io.to_node(local)
        doc.yaml_set_start_comment(YAML_HEADER)
        (folder / FILE_NAME).write_text(yaml_io.dump(doc), encoding="utf-8", newline="\n")
        for sub in WORKSPACE_DIRS:
            (folder / sub).mkdir()

    return _create(project, projects_dir, populate)


def _create(
    project: Project, projects_dir: Path, populate: Callable[[Path, Project], None]
) -> Path:
    target = project_dir(project.name, projects_dir)
    if target.exists() or target.is_symlink():
        raise ProjectError(f"project folder already exists: {target}")

    projects_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{project.name}.", suffix=".tmp", dir=projects_dir))
    try:
        populate(staging, project)
        if target.exists():
            raise ProjectError(f"project folder already exists: {target}")
        staging.rename(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target

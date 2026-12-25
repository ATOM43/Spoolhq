"""When a template is chosen, the stored choice, and the settings it leads to."""

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, ValidationError

from spoolhq.services.git import GitError, branch_sha, checked_out, run_git
from spoolhq.services.projects import (
    NO_TEST_COMMAND,
    Commands,
    Project,
    ProjectError,
    has_spec,
    parse_project,
)
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.templates import (
    TemplateContract,
    TemplateError,
    builtin_names,
    contract_settings,
    load_contract,
    open_template,
)

STACK_FILE = ".spoolhq/stack.json"
MAX_REASON = 300
PLAN_FIRST = "Generate a plan first; it chooses the stack"
NOT_THERE_YET = (
    "This template isn't in the repository yet: SpoolHQ puts it there before the first"
    " ticket, so none of its files can be read or named as a source.\n\n"
)


class StackError(ProjectError):
    """No stack can be chosen or applied; the message is for the user."""


def _is_empty_projects(path: str) -> bool:
    """Whether a project that has nothing yet may track ``path``."""
    if path.startswith("docs/") or path == ".gitignore":
        return True
    return "/" not in path and path.startswith(("README", "LICENSE"))


def tracked_files(repo: Path) -> list[str]:
    listed = run_git(["ls-files", "-z"], repo).check().stdout
    return [path for path in listed.split("\0") if path]


def can_choose(settings: Project) -> bool:
    """Whether planning chooses a template for this project: it has no commands and no
    template, its default branch is checked out with a commit, and it tracks no code."""
    if settings.template is not None or any(settings.commands.model_dump().values()):
        return False
    repo, branch = settings.repo_path, settings.default_branch
    try:
        # A folder inside a repository would hide the rest of it from ls-files.
        inside = run_git(["rev-parse", "--show-prefix"], repo).check().stdout.strip()
        return (
            not inside
            and checked_out(repo, branch)
            and branch_sha(repo, branch) is not None
            and all(_is_empty_projects(path) for path in tracked_files(repo))
        )
    except GitError:
        return False


def no_commands_reason(settings: Project) -> str:
    """Why a project without a ``test`` command can't have a ticket drafted."""
    return PLAN_FIRST if can_choose(settings) else NO_TEST_COMMAND


def check_choosable(settings: Project, *, projects_dir: Path) -> None:
    """StackError unless a template can be chosen from the project's spec."""
    if not can_choose(settings):
        raise StackError(NO_TEST_COMMAND)
    if not has_spec(settings.name, projects_dir=projects_dir):
        raise StackError("Write a spec first")


# --- the choice -------------------------------------------------------------------------


def _reason(value: str) -> str:
    value = value.strip()
    if not value or not all(char.isprintable() or char == "\u00a0" for char in value):
        raise ValueError("must be one non-empty line")
    if len(value) > MAX_REASON:
        raise ValueError(f"has {len(value)} characters, at most {MAX_REASON}")
    return value


Reason = Annotated[str, AfterValidator(_reason)]


class Choice(BaseModel):
    """``stack.json``."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    template: str
    version: str
    """SpoolHQ's, when the template was chosen."""
    reason: Reason
    """The agent's (untrusted)."""
    inputs: str
    """The hash of the spec, the prompt and the templates' contracts."""


def read_choice(workspace: Path) -> Choice | None:
    """The stored choice; None without one, or when it isn't one SpoolHQ would write."""
    try:
        choice = Choice.model_validate_json((workspace / STACK_FILE).read_bytes())
    except (OSError, ValidationError):
        return None
    return choice if choice.template in builtin_names() else None


def write_choice(workspace: Path, choice: Choice) -> None:
    path = workspace / STACK_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, choice.model_dump_json(indent=2) + "\n")
    except OSError as exc:
        raise StackError(f"cannot write {STACK_FILE}: {exc}") from exc


# --- the settings after approval --------------------------------------------------------


@dataclass(frozen=True)
class PlannedStack:
    """A chosen template that isn't applied yet."""

    choice: Choice
    contract: TemplateContract
    settings: Project
    """The project's settings as approval will write them; until then only in memory."""

    @property
    def design_description(self) -> str:
        """The template for the design run, which may only name files that are there."""
        return NOT_THERE_YET + self.contract.description


def planned_stack(settings: Project, choice: Choice) -> PlannedStack:
    """``settings`` with everything the creation job takes from a template
    (``contract_settings``). What the user already set stays."""
    try:
        with open_template(choice.template) as found:
            contract = load_contract(found.root, found.label)
            info = {"name": contract.name, "source": found.source, "ref": found.ref}
    except TemplateError as exc:
        raise StackError(str(exc)) from exc
    data: dict[str, Any] = settings.model_dump(mode="json", exclude_unset=True)
    if data.get("template") is None:
        data["template"] = info
    commands = data.setdefault("commands", {})
    for name in Commands.model_fields:
        if not commands.get(name) and (value := getattr(contract.commands, name)):
            commands[name] = value
    for section, values in contract_settings(contract).items():
        current = getattr(settings, section)
        for key, value in values.items():
            # A new project's file spells out every default, so only another value is the user's.
            if getattr(current, key) == type(current).model_fields[key].default:
                data.setdefault(section, {})[key] = value
    return PlannedStack(choice, contract, parse_project(settings.name, data))

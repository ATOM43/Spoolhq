"""When a template is chosen or existing code set up, the stored choice, and the settings it
leads to."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from spoolhq.services.git import GitError, branch_sha, checked_out, run_git
from spoolhq.services.projects import (
    NO_TEST_COMMAND,
    PLAN_DIR,
    Commands,
    Project,
    ProjectError,
    has_spec,
    parse_project,
)
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.stack.existing import (
    CANT_SET_UP,
    SETUP_COMMANDS,
    CannotSetUp,
    CodeFiles,
    CodeStack,
    declared,
    find_stack,
    missing_error,
    read_branch,
)
from spoolhq.services.stack.new_stack import NEW_STACK_COMMANDS, Line, NewStack, package_key
from spoolhq.services.templates import (
    TemplateContract,
    TemplateError,
    builtin_names,
    contract_settings,
    load_contract,
    open_template,
)

STACK_FILE = ".spoolhq/stack.json"
PLAN_FIRST = "Generate a plan first; it chooses the stack"
SET_UP_FIRST = (
    "Plan new work first; its first ticket sets the commands up. Or set the test command in"
    " Settings"
)
NOT_THERE_YET = (
    "This template isn't in the repository yet: SpoolHQ puts it there before the first"
    " ticket, so none of its files can be read or named as a source.\n\n"
)
NO_CODE_YET = (
    "No template: the project is built from nothing on the stack below, so there are no files"
    " to read or to name as a source.\n\n"
)


class StackError(ProjectError):
    """No stack can be chosen or applied; the message is for the user."""


def _is_empty_projects(path: str) -> bool:
    """Whether a project that has nothing yet may track ``path``."""
    if path.startswith("docs/") or path == ".gitignore":
        return True
    return "/" not in path and path.startswith(("README", "LICENSE"))


def _is_empty(settings: Project, paths: Iterable[str]) -> bool:
    """Whether a project that tracks only ``paths`` has nothing yet; its own plan in the
    repository doesn't count."""
    plan = f"{PLAN_DIR}/" if settings.plan == "repository" else None
    return all(_is_empty_projects(p) or (plan is not None and p.startswith(plan)) for p in paths)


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
            and _is_empty(settings, tracked_files(repo))
        )
    except GitError:
        return False


def no_commands_reason(settings: Project) -> str:
    """Why a project without a ``test`` command can't have a ticket drafted or run."""
    return PLAN_FIRST if can_choose(settings) else setup_refusal(settings) or SET_UP_FIRST


def _find_code(settings: Project) -> tuple[CodeFiles, CodeStack]:
    try:
        empty = _is_empty(settings, tracked_files(settings.repo_path))
    except GitError:
        empty = False
    if settings.template is not None or settings.commands.test or empty:
        raise StackError(NO_TEST_COMMAND)
    try:
        files = read_branch(settings)
        return files, find_stack(files, settings.commands)
    except CannotSetUp as exc:
        raise StackError(CANT_SET_UP.format(exc)) from exc


def code_to_set_up(settings: Project) -> tuple[CodeFiles, CodeStack]:
    """Existing code whose commands the first ticket of a plan can set up. Raises StackError
    with the reason when it can't; the message is for the user."""
    files, code = _find_code(settings)
    if error := missing_error(code.programs, settings.repo_path):
        raise StackError(error)
    return files, code


def setup_refusal(settings: Project) -> str | None:
    """Why a plan can't set up the commands of a project that has code; None when it can."""
    try:
        code_to_set_up(settings)
    except StackError as exc:
        return str(exc)
    return None


def still_fits(settings: Project, choice: "Choice") -> bool:
    """Whether what ``choice`` was made for is there as it was."""
    if choice.code is None or choice.stack is None:
        return can_choose(settings) or template_is_there(settings, choice)
    try:
        files, code = _find_code(settings)
    except StackError:
        return False
    there = declared(files, code)
    return code == choice.code and not any(
        package_key(language, name) in {package_key(language, n) for n in there[language]}
        for language, names in choice.stack.dependencies.items()
        for name in names
    )


def check_choosable(settings: Project, *, projects_dir: Path) -> None:
    """StackError unless a template can be chosen from the project's spec, or its code be set
    up."""
    if not can_choose(settings):
        code_to_set_up(settings)
    if not has_spec(settings.name, projects_dir=projects_dir):
        raise StackError("Write a spec first")


# --- the choice -------------------------------------------------------------------------


class Choice(BaseModel):
    """``stack.json``: exactly one of ``template`` and ``stack``."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    template: str | None
    stack: NewStack | None = None
    """What the project is set up with when no template fits."""
    code: CodeStack | None = None
    """What code found, when the project has some already; ``stack`` then names only the
    packages to add."""
    version: str
    """SpoolHQ's, when the choice was made."""
    reason: Line
    """The agent's (untrusted)."""
    inputs: str
    """The hash of the spec, the prompt and the templates' contracts; for existing code of its
    manifests, the prompt and the set commands."""

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.template is None) == (self.stack is None) or (self.code and not self.stack):
            raise ValueError("needs a template or a stack")
        return self


def read_choice(workspace: Path) -> Choice | None:
    """The stored choice; None without one, or when it isn't one SpoolHQ would write."""
    try:
        choice = Choice.model_validate_json((workspace / STACK_FILE).read_bytes())
    except (OSError, ValidationError):
        return None
    return choice if choice.stack or choice.template in builtin_names() else None


def write_choice(workspace: Path, choice: Choice) -> None:
    path = workspace / STACK_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, choice.model_dump_json(indent=2) + "\n")
    except OSError as exc:
        raise StackError(f"cannot write {STACK_FILE}: {exc}") from exc


def template_message(template: str) -> str:
    """How the subject of a template's commit starts; the version follows."""
    return f"chore: generate from {template} "


def template_is_there(settings: Project, choice: Choice) -> bool:
    """Whether an approval stopped after it committed the chosen template and before the plan:
    the project was empty before that commit, and got nothing else since."""
    if settings.plan != "repository" or choice.template is None or settings.template is not None:
        return False
    if any(settings.commands.model_dump().values()):
        return False
    repo, branch = settings.repo_path, settings.default_branch
    try:
        log = run_git(["log", "-n", "20", "--format=%H %s", branch], repo).check().stdout
        for sha, _, subject in (line.partition(" ") for line in log.splitlines()):
            if subject.startswith(template_message(choice.template)):
                before = run_git(["ls-tree", "-r", "-z", "--name-only", f"{sha}^"], repo)
                since = run_git(["diff", "-z", "--name-only", sha, branch], repo)
                paths = (before.check().stdout + since.check().stdout).split("\0")
                return _is_empty(settings, filter(None, paths))
    except GitError:
        pass
    return False


# --- the settings after approval --------------------------------------------------------


@dataclass(frozen=True)
class PlannedStack:
    """A chosen template or a new stack that isn't applied yet."""

    choice: Choice
    contract: TemplateContract | None
    """The template's; None for a new stack."""
    settings: Project
    """The project's settings as approval will write them; until then only in memory."""

    @property
    def title(self) -> str:
        """``stack: fastapi-react``, for a log and the CLI."""
        if self.choice.code is not None:
            return "setup: existing code"
        return f"stack: {self.choice.template or 'new stack'}"

    @property
    def label(self) -> str:
        return self.choice.template or ("the setup" if self.choice.code else "the new stack")

    @property
    def summary(self) -> str | None:
        """The template's, or the agent's (untrusted) for a new stack."""
        if self.choice.stack is not None:
            return self.choice.stack.summary
        return self.contract.summary if self.contract else None

    @property
    def description(self) -> str | None:
        """The template's, for the planner."""
        return self.contract.description if self.contract else None

    @property
    def design_description(self) -> str | None:
        """The stack for the design run, which may only name files that are there. None for
        existing code, which it reads itself."""
        if self.choice.code is not None:
            return None
        if self.choice.stack is not None:
            return NO_CODE_YET + "\n".join([self.choice.stack.summary, *self.choice.stack.listed()])
        return NOT_THERE_YET + (self.description or "")


def _fill(data: dict[str, Any], current: BaseModel, values: Mapping[str, Any]) -> None:
    """Put a template's ``values`` in a section's ``data`` where ``current`` has the default. A
    new project's file spells out every default, so only another value is the user's."""
    for key, value in values.items():
        if isinstance(value, Mapping):
            _fill(data.setdefault(key, {}), getattr(current, key), value)
        elif getattr(current, key) == type(current).model_fields[key].default:
            data[key] = value


def planned_stack(settings: Project, choice: Choice) -> PlannedStack:
    """``settings`` with everything the creation job takes from a template
    (``contract_settings``), or with a new stack's fixed commands. What the user already
    set stays, and existing code gets only the commands that it lacks."""
    data: dict[str, Any] = settings.model_dump(mode="json", exclude_unset=True)
    if choice.code is not None:
        commands = data.setdefault("commands", {})
        commands.update({n: f"just {n}" for n in SETUP_COMMANDS if not commands.get(n)})
        return PlannedStack(choice, None, parse_project(settings.name, data))
    if choice.template is None:
        data["commands"] = NEW_STACK_COMMANDS.model_dump(exclude_none=True)
        return PlannedStack(choice, None, parse_project(settings.name, data))
    try:
        with open_template(choice.template) as found:
            contract = load_contract(found.root, found.label)
            info = {"name": contract.name, "source": found.source, "ref": found.ref}
    except TemplateError as exc:
        raise StackError(str(exc)) from exc
    if data.get("template") is None:
        data["template"] = info
    commands = data.setdefault("commands", {})
    for name in Commands.model_fields:
        if not commands.get(name) and (value := getattr(contract.commands, name)):
            commands[name] = value
    for section, values in contract_settings(contract).items():
        _fill(data.setdefault(section, {}), getattr(settings, section), values)
    return PlannedStack(choice, contract, parse_project(settings.name, data))

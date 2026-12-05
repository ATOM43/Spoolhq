"""The ``project.yaml`` model.

Every model forbids unknown keys, so a typo is an error rather than a silently ignored
setting. Validation also checks the repository on disk (read-only git calls).
"""

import re
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_serializer,
)

from spoolhq.services.agents import READ_ONLY_SHELL, AgentRunner, backend_names, make_runner
from spoolhq.services.gates import (
    DEFAULT_ACCEPTANCE_DIR,
    DEFAULT_EXEMPT,
    DEFAULT_MAX_FILE_LINES,
    DEFAULT_TEST_PATHS,
    DEFAULT_TIMEOUTS,
    check_gate_command,
)
from spoolhq.services.git import (
    GitError,
    github_repo,
    has_local_branch,
    is_branch_name,
    is_work_tree,
)
from spoolhq.services.projects.run_settings import RunSettings

Role = Literal["planner", "implementer", "reviewer"]
READ_ONLY_ROLES: tuple[Role, ...] = ("planner", "reviewer")
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
SLUG_RULE = "must be 1-63 lowercase letters, digits or hyphens, starting with a letter or digit"

LOCKFILES = (
    "uv.lock",
    "poetry.lock",
    "pnpm-lock.yaml",
    "package-lock.json",
    "yarn.lock",
    "Cargo.lock",
)
"""File names that don't count toward the merge policy's diff size (they are protected)."""
DEFAULT_PROTECTED_PATHS = (
    # CI and tooling
    ".github/**",
    "justfile",
    "Makefile",
    "**/Dockerfile",
    "docker-compose*.yml",
    # migrations
    "**/migrations/**",
    "**/alembic/**",
    # auth and security
    "**/auth/**",
    "**/*auth*.py",
    "**/security/**",
    # dependencies
    "**/pyproject.toml",
    "**/package.json",
    "**/Cargo.toml",
    *(f"**/{name}" for name in LOCKFILES),
    # agent instructions
    "CLAUDE.md",
    "**/CLAUDE.md",
    ".claude/**",
    "prompts/**",
)

# Set as validation context by load_project, so `name` must match the folder name.
FOLDER_NAME_CONTEXT = "folder_name"
# Set by the creation job's first step, which writes the workspace before the repo exists.
SKIP_REPO_CONTEXT = "skip_repo_check"


def check_slug(value: str) -> str:
    if not SLUG_RE.fullmatch(value):
        raise ValueError(SLUG_RULE)
    return value


def check_github_url(value: str) -> str:
    try:
        github_repo(value)
    except ValueError:
        raise ValueError("not a GitHub URL") from None
    return value


def _check_not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be empty")
    return value


NonEmptyStr = Annotated[str, AfterValidator(_check_not_blank)]
# Run by the gates without a shell, so shell syntax is refused (docs/gates.md).
GateCommand = Annotated[NonEmptyStr, AfterValidator(check_gate_command)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


NO_TEST_COMMAND = "Set the stack commands in project.yaml first"
"""Why a project without a ``test`` command can't plan or run tickets."""


class Commands(_Strict):
    """Each optional; a project without ``test`` can't run tickets (NO_TEST_COMMAND).
    ``smoke`` is the smoke gate's command; ``format`` and ``start`` (long-running, no
    reload) are declared for the template contract and later tickets."""

    install: GateCommand | None = None
    lint: GateCommand | None = None
    test: GateCommand | None = None
    format: GateCommand | None = None
    smoke: GateCommand | None = None
    start: GateCommand | None = None

    def for_implementer(self) -> dict[str, str]:
        """The commands the implementer may run: the set ones but ``install``, which only
        the gates run, outside the sandbox (DECISIONS 91), and ``start``, which never
        exits."""
        return {
            name: cmd
            for name, cmd in self.model_dump().items()
            if name not in ("install", "start") and cmd
        }


class Budget(_Strict):
    usd: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    tokens: int | None = Field(default=None, gt=0)


def _check_base_url(value: str) -> str:
    """http(s) only, plain http only to this machine, and no credentials in the URL."""
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError as exc:
        raise ValueError(f"{value!r} is not a valid URL") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"{value!r} must be an http or https URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("must not contain a username or password")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK_HOSTS:
        raise ValueError(f"{value!r}: plain http is allowed only for localhost; use https")
    return value


def _check_backend(value: str) -> str:
    names = backend_names()
    if value not in names:
        raise ValueError(f"unknown backend {value!r}; expected one of: {', '.join(names)}")
    return value


BackendName = Annotated[str, AfterValidator(_check_backend)]
USE_DEFAULT = "default"
"""A role's ``backend: default``: the role uses ``agents.default``."""

_MODEL_NAME = re.compile(r"[A-Za-z0-9._:/@][A-Za-z0-9._:/@-]{0,99}")


def _check_model(value: str) -> str:
    """1 to 100 of ``A-Z a-z 0-9 . _ : / @ -``, not starting with ``-``, so a model name
    passed as its own argument can never read as a command-line flag."""
    if not _MODEL_NAME.fullmatch(value):
        raise ValueError(
            "must be 1 to 100 characters from A-Z a-z 0-9 . _ : / @ - and not start with -"
        )
    return value


ModelName = Annotated[str, AfterValidator(_check_model)]
ModelSource = Literal["role", "backend", "default"]


class BackendSettings(_Strict):
    """A custom endpoint and model for one backend, e.g. a local Ollama server."""

    base_url: Annotated[str, AfterValidator(_check_base_url)] | None = None
    model: ModelName | None = None


class RoleSettings(_Strict):
    """A role's backend and, optionally, its own model. Written back as the plain backend
    name when it has no model, so files without role models stay as they are."""

    backend: Annotated[str, AfterValidator(lambda v: _role_backend(v))] = USE_DEFAULT
    model: ModelName | None = None

    @model_serializer
    def _dump(self) -> str | dict[str, str]:
        data = {"backend": self.backend} if "backend" in self.model_fields_set else {}
        if self.model is not None:
            data["model"] = self.model
        return self.backend if set(data) == {"backend"} else data


def _role_backend(value: str) -> str:
    return value if value == USE_DEFAULT else _check_backend(value)


def _role_from_name(value: object) -> object:
    """``reviewer: codex-cli`` is ``{backend: codex-cli}``; a bad name names the role."""
    return {"backend": _role_backend(value)} if isinstance(value, str) else value


RoleField = Annotated[RoleSettings | None, BeforeValidator(_role_from_name)]


class Agents(_Strict):
    default: BackendName = "claude-code-cli"
    planner: RoleField = None
    implementer: RoleField = None
    reviewer: RoleField = None
    backends: dict[BackendName, BackendSettings] = Field(default_factory=dict)
    budget_per_ticket: Budget | None = None

    def backend_for(self, role: Role) -> str:
        """The role's backend: its override, or ``default``."""
        settings: RoleSettings | None = getattr(self, role)
        if settings is None or settings.backend == USE_DEFAULT:
            return self.default
        return settings.backend

    def model_for(self, role: Role) -> tuple[str | None, ModelSource]:
        """The role's model and where it comes from: the role's own, else its backend's,
        else none (the backend's own default)."""
        settings: RoleSettings | None = getattr(self, role)
        if settings is not None and settings.model is not None:
            return settings.model, "role"
        backend = self.backends.get(self.backend_for(role))
        if backend is not None and backend.model is not None:
            return backend.model, "backend"
        return None, "default"

    def runner_for(self, role: Role) -> AgentRunner:
        """The role's runner, with its backend's ``base_url`` and the role's model."""
        name = self.backend_for(role)
        backend = self.backends.get(name, BackendSettings())
        return make_runner(name, base_url=backend.base_url, model=self.model_for(role)[0])

    def shell_warnings(self) -> list[str]:
        """A warning for each read-only role on a backend whose agent has a shell."""
        return [
            f"warning: the {role} uses {name}, which can run read-only shell commands "
            "(Claude Code's has no shell)"
            for role in READ_ONLY_ROLES
            if (name := self.backend_for(role)) in READ_ONLY_SHELL
        ]


class Limits(_Strict):
    gate_retries: int = Field(default=3, ge=0, le=10)
    review_retries: int = Field(default=2, ge=0, le=10)
    max_usage_pause_h: int = Field(default=24, ge=1, le=720)
    """A usage limit resetting further out blocks the ticket instead of pausing (T81)."""


def _check_path_pattern(value: str) -> str:
    if value.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", value):
        raise ValueError(f"must be a repo-relative pattern, got {value!r}")
    if ".." in value.split("/"):
        raise ValueError(f"must not contain '..', got {value!r}")
    return value


PathPattern = Annotated[NonEmptyStr, AfterValidator(_check_path_pattern)]


class MergePolicy(_Strict):
    """When an approved ticket needs a person (docs/merge-policy.md)."""

    max_diff_lines: int = Field(default=400, ge=10, le=100_000)
    protected_paths: list[PathPattern] = Field(
        default_factory=lambda: list(DEFAULT_PROTECTED_PATHS)
    )
    """Replaces the default list."""
    protected_paths_extra: list[PathPattern] = Field(default_factory=list)
    """Added to ``protected_paths``."""
    new_dependencies: Literal["approve", "allow"] = "approve"
    """``approve``: a ticket adding a dependency to a manifest needs a person."""

    def protected(self) -> list[str]:
        return [*self.protected_paths, *self.protected_paths_extra]


class GitSettings(_Strict):
    remote: Annotated[str, AfterValidator(check_github_url)] | None = None


class ContextSettings(_Strict):
    """The implementer prompt's size budget, history depth and code map (docs/context.md)."""

    max_chars: int = Field(default=120_000, ge=20_000, le=2_000_000)
    progress_entries: int = Field(default=3, ge=1, le=1_000)
    """How many of the newest ``PROGRESS.md`` entries the prompt includes."""
    decisions_lines: int = Field(default=20, ge=1, le=10_000)
    """How many of the newest non-blank ``DECISIONS.md`` lines the prompt includes."""
    code_map_chars: int = Field(default=8_000, ge=0, le=100_000)
    """The cap on the Graphify code map in the implementer's and planner's prompts;
    0 leaves it out (see docs/codegraph.md)."""
    evidence_chars: int = Field(default=8_000, ge=0, le=100_000)
    """The cap on the planner's evidence block (sample data, asserted test literals);
    0 leaves it out (see docs/planner.md)."""
    sample_data_dir: PathPattern | None = None
    """The repo folder holding the project's sample data, if it declares one; the
    planner inventories it. Nothing is guessed when it is unset."""


DecisionArea = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]


class NotesSettings(_Strict):
    """The notes files SpoolHQ writes at merge (docs/integration.md#notes-files)."""

    decision_areas: list[DecisionArea] = Field(
        default_factory=lambda: ["general", "api", "data", "ui", "infra", "testing"],
        min_length=1,
        max_length=30,
    )
    """Each decision goes to ``docs/decisions/<area>.md``; the agent picks one of these."""

    @field_validator("decision_areas")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("decision areas must be unique")
        return value


class GateTimeouts(_Strict):
    """Seconds each gate may run before its process tree is stopped (docs/gates.md)."""

    install: int = Field(default=DEFAULT_TIMEOUTS["install"], ge=10, le=7_200)
    lint: int = Field(default=DEFAULT_TIMEOUTS["lint"], ge=10, le=7_200)
    test: int = Field(default=DEFAULT_TIMEOUTS["test"], ge=10, le=7_200)


class SmokeSettings(_Strict):
    """The smoke gate: ``enabled: false`` records it as skipped without running it."""

    enabled: bool = True
    timeout_s: int = Field(default=DEFAULT_TIMEOUTS["smoke"], ge=1, le=7_200)


class AcceptanceSettings(_Strict):
    """The acceptance gate (docs/gates.md#acceptance). ``start`` overrides
    ``commands.start`` for a repo with no template; it gets a free port as last argument."""

    start: GateCommand | None = None
    timeout_s: int = Field(default=DEFAULT_TIMEOUTS["acceptance"], ge=1, le=7_200)


class GatesSettings(_Strict):
    timeouts: GateTimeouts = Field(default_factory=GateTimeouts)
    smoke: SmokeSettings = Field(default_factory=SmokeSettings)
    acceptance: AcceptanceSettings = Field(default_factory=AcceptanceSettings)
    acceptance_dir: PathPattern = DEFAULT_ACCEPTANCE_DIR
    """Where the acceptance cases live, one ``<ticket>.yaml`` each; the implementer may
    not change anything under it."""
    max_file_lines: int = Field(default=DEFAULT_MAX_FILE_LINES, ge=0, le=1_000_000)
    """The file-size gate's limit for files a ticket adds or changes; 0 turns it off."""
    max_file_lines_exempt: list[PathPattern] = Field(default_factory=lambda: list(DEFAULT_EXEMPT))
    """Globs the file-size gate skips; replaces the default list."""
    test_paths: list[PathPattern] = Field(default_factory=lambda: list(DEFAULT_TEST_PATHS))
    """Globs naming test files, for the test guard; replaces the default list."""
    coverage_report: PathPattern | None = None
    """The coverage report the test command writes (Cobertura XML or a JSON summary)."""
    secret_scan_allow: list[PathPattern] = Field(default_factory=list)
    """Globs the secret scan skips."""

    def command_timeouts(self) -> dict[str, int]:
        """Each command gate's timeout, as ``run_gates`` takes them."""
        return {**self.timeouts.model_dump(), "smoke": self.smoke.timeout_s}


class StatusMap(_Strict):
    """The tracker status each ticket status shows as, compared case-insensitively.
    The defaults are a new ClickUp list's three statuses."""

    draft: NonEmptyStr = "to do"
    ready: NonEmptyStr = "to do"
    running: NonEmptyStr = "in progress"
    awaiting_approval: NonEmptyStr = "in progress"
    blocked: NonEmptyStr = "in progress"
    done: NonEmptyStr = "complete"


class Tracker(_Strict):
    """One-way sync of tickets to an issue tracker (docs/tracker.md). ``kind`` names the
    adapter in ``services/tracker/registry.py``; any other value fails validation."""

    kind: Literal["clickup"] = "clickup"
    list_id: NonEmptyStr
    status_map: StatusMap = Field(default_factory=StatusMap)
    comment_on_runs: bool = True


class TemplateInfo(_Strict):
    """The stack template the repository was generated from (``spool init --template``)."""

    name: NonEmptyStr
    source: NonEmptyStr
    """The built-in name, the local folder or the git URL given to ``--template``."""
    ref: NonEmptyStr | None = None
    """The resolved commit (git templates) or SpoolHQ's version (built-ins)."""


class Project(_Strict):
    name: str
    repo: str
    default_branch: NonEmptyStr = Field(default="main", validate_default=True)
    template: TemplateInfo | None = None
    commands: Commands = Field(default_factory=Commands)
    agents: Agents = Field(default_factory=Agents)
    limits: Limits = Field(default_factory=Limits)
    merge_policy: MergePolicy = Field(default_factory=MergePolicy)
    git: GitSettings = Field(default_factory=GitSettings)
    tracker: Tracker | None = None
    context: ContextSettings = Field(default_factory=ContextSettings)
    notes: NotesSettings = Field(default_factory=NotesSettings)
    gates: GatesSettings = Field(default_factory=GatesSettings)
    run: RunSettings = Field(default_factory=RunSettings)

    @property
    def repo_path(self) -> Path:
        """The repository folder, with ``~`` expanded."""
        return Path(self.repo).expanduser()

    @field_validator("name")
    @classmethod
    def _name_is_slug(cls, value: str, info: ValidationInfo) -> str:
        check_slug(value)
        folder = (info.context or {}).get(FOLDER_NAME_CONTEXT)
        if folder is not None and value != folder:
            raise ValueError(f"{value!r} does not match the project folder name {folder!r}")
        return value

    @field_validator("repo")
    @classmethod
    def _repo_is_work_tree(cls, value: str, info: ValidationInfo) -> str:
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise ValueError(f"must be an absolute path (or start with ~), got {value!r}")
        if (info.context or {}).get(SKIP_REPO_CONTEXT):
            return value
        if not path.exists():
            raise ValueError(f"path does not exist: {path}")
        if not path.is_dir():
            raise ValueError(f"not a folder: {path}")
        try:
            work_tree = is_work_tree(path)
        except GitError as exc:
            raise ValueError(str(exc)) from exc
        if not work_tree:
            raise ValueError(f"not a git work tree: {path}")
        return value

    @field_validator("default_branch")
    @classmethod
    def _branch_exists(cls, value: str, info: ValidationInfo) -> str:
        repo = info.data.get("repo")
        if repo is None or (info.context or {}).get(SKIP_REPO_CONTEXT):
            # The repo itself is invalid and already reported.
            return value
        path = Path(repo).expanduser()
        try:
            if not is_branch_name(path, value):
                raise ValueError(f"{value!r} is not a valid branch name")
            exists = has_local_branch(path, value)
        except GitError as exc:
            raise ValueError(str(exc)) from exc
        if not exists:
            raise ValueError(f"branch {value!r} not found in {path}")
        return value

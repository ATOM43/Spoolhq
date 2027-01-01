"""The ticket frontmatter model.

Fields are strict (no ``"1"`` -> ``1`` coercion) and unknown keys are errors, so a typo
never silently falls back to a default. Only single files are checked here; unknown
dependencies and cycles are checks on the whole plan.
"""

from collections.abc import Iterable, Sequence
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from spoolhq.core.globs import glob_matches
from spoolhq.core.ids import FEATURE_ID_RE, FEATURE_ID_RULE, TICKET_ID_RE, TICKET_ID_RULE

TicketStatus = Literal["draft", "ready", "running", "awaiting_approval", "blocked", "done"]
TICKET_STATUSES: tuple[str, ...] = get_args(TicketStatus)

MAX_ESTIMATE_H = 40

# Set as validation context by the store, so `id` must match the file-name prefix.
FILE_ID_CONTEXT = "file_id"

ALLOW_DELETIONS = "allow_deletions"
_WILDCARDS = frozenset("*?[")
MAX_INPUTS = 30
MAX_INPUT_CHARS = 500


def glob_problem(glob: str) -> str | None:
    """Why ``glob`` may not go in ``allow_deletions``, or None. It must start with a
    literal directory and may wildcard only below it, so it can never wave every test
    file through (``*``, ``**``, ``*.py``, ``test_*.py``, ``**/tests/x.py``)."""
    parts = glob.split("/")
    if "/" not in glob:
        return f"{glob!r} has no directory: name the folder, like backend/tests/{glob}"
    if glob.startswith("/") or "\\" in glob or "" in parts or {".", ".."} & set(parts):
        return f"{glob!r} must be a relative path with no empty, '.' or '..' parts"
    if _WILDCARDS & set(parts[0]):
        return f"{glob!r} must start with a directory name, not a wildcard"
    return None


def path_problem(path: str) -> str | None:
    """Why ``path`` may not go in ``inputs``, or None: one file or folder of the repository,
    exactly as it is there."""
    parts = path.split("/")
    relative = not path.startswith("/") and "\\" not in path and path[1:2] != ":"
    if not relative or "" in parts or {".", ".."} & set(parts):
        return f"{path!r} must be a relative path with no empty, '.' or '..' parts"
    if len(path) > MAX_INPUT_CHARS or not path.isprintable() or path != path.strip():
        return f"{path[:80]!r} must be one line of at most {MAX_INPUT_CHARS} characters"
    if {"*", "?"} & set(path):
        return f"{path!r} has a wildcard, but paths are exact: name each file, or their folder"
    return None


def path_problems(paths: Sequence[str]) -> list[str]:
    """Why ``paths`` can't be a ticket's ``inputs``."""
    if len(paths) > MAX_INPUTS:
        return [f"has {len(paths)} paths, at most {MAX_INPUTS}: name a folder instead"]
    problems = [problem for path in paths if (problem := path_problem(path))]
    repeated = [path for path in dict.fromkeys(paths) if paths.count(path) > 1]
    return problems + [f"{path!r} is listed more than once" for path in repeated]


def clean_paths(paths: Iterable[str]) -> list[str]:
    """``paths`` as they are written by hand or by a model: a folder may end in one slash."""
    return list(dict.fromkeys(path.strip().removesuffix("/") for path in paths))


def unmatched_globs(globs: Iterable[str], files: Sequence[str]) -> list[str]:
    """Warnings for the globs that match none of ``files`` (the repo's tracked files);
    not an error, since the file may come later."""
    return [
        f"{ALLOW_DELETIONS}: {glob!r} matches no file in the repo yet"
        for glob in globs
        if not any(glob_matches(glob, file) for file in files)
    ]


class TicketMeta(BaseModel):
    """The YAML frontmatter at the top of a ticket file."""

    model_config = ConfigDict(extra="forbid", strict=True, validate_assignment=True)

    id: str
    title: str
    phase: int = Field(ge=0)
    depends_on: list[str] = Field(default_factory=list)
    status: TicketStatus
    estimate_h: float = Field(gt=0, le=MAX_ESTIMATE_H, allow_inf_nan=False)
    review_required: bool = False
    tracker_ref: str | None = None
    allow_deletions: list[str] = Field(default_factory=list)
    """Test files the ticket may delete: anchored path globs (``glob_problem``)."""
    inputs: list[str] = Field(default_factory=list)
    """Files and folders the ticket reads and no ticket creates (``path_problem``)."""
    needs_examples: str | None = None
    """What the planner says it lacked to write a criterion with a concrete value."""
    unanchored_criteria: bool = False
    """No "Done when" item names a concrete value and ``needs_examples`` is empty."""
    screens: list[str] = Field(default_factory=list)
    """Ids of the UI spec's screens the ticket builds or changes (untrusted)."""
    ui_shell: bool = False
    """The ticket builds or changes the app's shell."""
    feature: str | None = None
    """The brief the ticket was planned from, like ``F01``. Only code writes it."""

    @field_validator("feature")
    @classmethod
    def _feature_id(cls, value: str | None) -> str | None:
        if value is not None and not FEATURE_ID_RE.fullmatch(value):
            raise ValueError(FEATURE_ID_RULE)
        return value

    @field_validator("id")
    @classmethod
    def _id_matches_file(cls, value: str, info: ValidationInfo) -> str:
        if not TICKET_ID_RE.fullmatch(value):
            raise ValueError(TICKET_ID_RULE)
        file_id = (info.context or {}).get(FILE_ID_CONTEXT)
        if file_id is not None and value != file_id:
            raise ValueError(f"{value!r} does not match the file name prefix {file_id!r}")
        return value

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("status", mode="before")
    @classmethod
    def _known_status(cls, value: object) -> object:
        # Runs before the Literal check so the message lists the statuses plainly.
        if not isinstance(value, str) or value not in TICKET_STATUSES:
            raise ValueError(f"must be one of {', '.join(TICKET_STATUSES)}")
        return value

    @field_validator("depends_on")
    @classmethod
    def _deps_are_ids(cls, value: list[str], info: ValidationInfo) -> list[str]:
        problems = []
        seen: set[str] = set()
        for dep in value:
            if not TICKET_ID_RE.fullmatch(dep):
                problems.append(f"{dep!r} is not a ticket id ({TICKET_ID_RULE})")
            elif dep == info.data.get("id"):
                problems.append(f"{dep} cannot depend on itself")
            elif dep in seen:
                problems.append(f"{dep} is listed more than once")
            seen.add(dep)
        if problems:
            raise ValueError("; ".join(dict.fromkeys(problems)))
        return value

    @field_validator("screens")
    @classmethod
    def _no_repeats(cls, value: list[str]) -> list[str]:
        if repeated := [s for s in dict.fromkeys(value) if value.count(s) > 1]:
            raise ValueError("; ".join(f"{s!r} is listed more than once" for s in repeated))
        return value

    @field_validator("allow_deletions")
    @classmethod
    def _anchored_globs(cls, value: list[str]) -> list[str]:
        problems = [problem for glob in value if (problem := glob_problem(glob))]
        if problems:
            raise ValueError("; ".join(problems))
        return value

    @field_validator("inputs")
    @classmethod
    def _exact_paths(cls, value: list[str]) -> list[str]:
        if problems := path_problems(value):
            raise ValueError("; ".join(problems))
        return value


class DoneItem(BaseModel):
    """One checklist item under a ticket's ``## Done when`` heading."""

    model_config = ConfigDict(frozen=True)

    text: str
    """The item without its check marker."""
    checked: bool
    check: str | None = None
    """How the item is proved, from a trailing ``<!-- check: X -->``: ``diff`` or
    ``gate:<name>`` when valid, anything else as written; None when there is no marker
    (a ticket older than the rule, read as ``diff``)."""

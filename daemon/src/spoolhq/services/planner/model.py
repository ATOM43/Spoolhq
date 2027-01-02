"""The plan the planner agent returns, and what ``generate_plan`` reports.

The agent's ``<plan>`` JSON is untrusted: it is validated with strict Pydantic models
(unknown keys refused), and every text field is cleaned to one line without control
characters before it reaches a ticket file.
"""

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from spoolhq.core.ids import TICKET_ID_RE, TICKET_ID_RULE
from spoolhq.services.agents import Outcome
from spoolhq.services.scheduler import PlanProblem, ProblemCode
from spoolhq.services.tickets import MAX_ESTIMATE_H, clean_paths, glob_problem, path_problems

MIN_ESTIMATE_H = 0.5
MAX_LINES = 5000
TITLE_MAX = 80


class PlannerError(Exception):
    """The plan can't be generated, written or approved; the message says why."""


class PlanInvalid(PlannerError):
    """The plan can't be approved; ``problems`` lists every problem, as the overview."""

    def __init__(self, problems: Sequence[PlanProblem]) -> None:
        super().__init__(
            "cannot approve the plan: " + "; ".join(problem.message for problem in problems)
        )
        self.problems = tuple(problems)


class InvalidPlan(PlannerError):
    """The planner's output can't be used; ``errors`` says why, one line each."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def one_line(text: str) -> str:
    """``text`` on one line: whitespace runs become one space, control characters go."""
    kept = (
        " " if char.isspace() else char
        for char in text
        if char.isspace() or unicodedata.category(char) not in ("Cc", "Cf")
    )
    return " ".join("".join(kept).split())


def clean_title(text: str) -> str:
    """One line of at most ``TITLE_MAX`` characters."""
    return one_line(text)[:TITLE_MAX].rstrip()


def _not_blank(value: str) -> str:
    if not value:
        raise ValueError("must not be empty")
    return value


def _clean_items(value: tuple[str, ...]) -> tuple[str, ...]:
    items = tuple(one_line(item) for item in value)
    if not all(items):
        raise ValueError("items must not be empty")
    return items


class PlannedItem(BaseModel):
    """One "Done when" item: its text and how it is proved. ``check`` is checked by
    ``checks.check_problem`` after parsing, so a missing or wrong one is re-asked or shown
    at approval rather than failing the whole plan."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    text: str
    check: str | None = None

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        return _not_blank(one_line(value))

    @field_validator("check")
    @classmethod
    def _check(cls, value: str | None) -> str | None:
        return None if value is None else one_line(value)


class PlannedTicket(BaseModel):
    """One ticket in the planner's ``<plan>`` block."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: str
    title: str
    phase: int = Field(ge=0)
    purpose: str
    depends_on: tuple[str, ...] = ()
    estimate_h: float = Field(allow_inf_nan=False)
    """A note for people: a number outside what a ticket's file may have becomes the nearest one."""
    expected_lines: int | None = Field(default=None, ge=1, le=MAX_LINES)
    """Changed lines without tests, lockfiles and generated files; None when an own prompt
    doesn't ask for it."""
    review_required: bool = False
    scope: tuple[str, ...] = Field(min_length=1)
    done_when: tuple[PlannedItem, ...] = Field(min_length=1)
    """A bare string is an item with no check, which validation then rejects."""
    allow_deletions: tuple[str, ...] = ()
    """Test files the ticket's scope removes, as anchored globs."""
    inputs: tuple[str, ...] = ()
    """Files and folders the ticket reads and no ticket creates."""
    needs_examples: str | None = None
    """What the planner lacked to state a concrete expected value, when it had none."""
    interface: tuple[str, ...] | None = None
    """The routes and commands the ticket adds or changes, one per item; ``[]`` declares
    no external interface. None (left out) is ``undeclared_interface``."""
    screens: tuple[str, ...] = ()
    """The UI spec's screens the ticket builds or changes; ``screens.assign_screens`` checks
    them and ``ui_shell``."""
    ui_shell: bool = False
    """The ticket builds or changes the app's shell."""
    feature: Any = None
    """Ignored: only code says what feature a ticket is for."""

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not TICKET_ID_RE.fullmatch(value):
            raise ValueError(TICKET_ID_RULE)
        return value

    @field_validator("estimate_h")
    @classmethod
    def _estimate(cls, value: float) -> float:
        return min(max(value, MIN_ESTIMATE_H), MAX_ESTIMATE_H)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        return _not_blank(clean_title(value))

    @field_validator("purpose")
    @classmethod
    def _purpose(cls, value: str) -> str:
        return _not_blank(one_line(value))

    @field_validator("scope")
    @classmethod
    def _items(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _clean_items(value)

    @field_validator("done_when", mode="before")
    @classmethod
    def _bare_items(cls, value: object) -> object:
        if isinstance(value, list | tuple):
            return tuple({"text": item} if isinstance(item, str) else item for item in value)
        return value

    @field_validator("interface")
    @classmethod
    def _interface(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        return None if value is None else _clean_items(value)

    @field_validator("screens")
    @classmethod
    def _screens(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(value))

    @field_validator("needs_examples")
    @classmethod
    def _needs(cls, value: str | None) -> str | None:
        return one_line(value) or None if value is not None else None

    @field_validator("allow_deletions")
    @classmethod
    def _globs(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if problems := [problem for glob in value if (problem := glob_problem(glob))]:
            raise ValueError("; ".join(problems))
        return value

    @field_validator("inputs")
    @classmethod
    def _inputs(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        value = tuple(clean_paths(value))
        if problems := path_problems(value):
            raise ValueError("; ".join(problems))
        return value


class PlanOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    tickets: tuple[PlannedTicket, ...] = Field(min_length=1)
    coverage: Any = None
    """One entry per part of the task. Read by ``task_parts.check_coverage``, so that a missing
    or wrong one is asked about instead of failing the plan."""
    understood: Any = None
    """How the planner read the task. Read by ``understood.check_understood``, likewise."""


@dataclass(frozen=True)
class PlanNote:
    """Something to ask the planner about once, and to show as a warning if it stays."""

    code: ProblemCode
    ticket: str | None
    """None when it is about the whole plan."""
    message: str
    text: str = ""
    """The task's own words it is about (untrusted)."""
    count: int = 1
    """How many problems it stands for, when two answers are compared."""


@dataclass(frozen=True)
class NotBuilt:
    """A part of the task that the plan leaves out, with the planner's reason."""

    part: str
    text: str
    why: str
    """``person`` or ``out_of_scope``."""
    note: str


@dataclass(frozen=True)
class Understood:
    """One thing the planner read in the task, or chose where the task leaves it open."""

    text: str
    kind: str
    """``stated`` or ``assumed``."""
    parts: Mapping[str, str]
    """The task's parts it rests on, like ``S12``, each with its first words (untrusted)."""


@dataclass(frozen=True)
class PlanNotes:
    """What the checks against the task found, kept in ``plan.json`` for the review."""

    warnings: tuple[PlanNote, ...] = ()
    not_built: tuple[NotBuilt, ...] = ()
    understood: tuple[Understood, ...] = ()
    misread: tuple[PlanNote, ...] = ()
    """What is wrong with the answer's ``understood``: only asked about, never kept."""
    expected_lines: Mapping[str, int] = field(default_factory=dict)
    """Ticket id → its size, for the tickets that have one."""


@dataclass(frozen=True)
class PlanResult:
    """What one ``generate_plan`` call did; ``error`` is None when the plan was written."""

    outcome: Outcome
    error: str | None
    written: tuple[str, ...]
    """Ids of the draft files written, in id order."""
    deleted: tuple[str, ...]
    """Ids of the unedited drafts the new plan dropped."""
    kept: tuple[str, ...]
    """Ids of the tickets kept as they were (not drafts, edited or hand-made drafts)."""
    rejected: tuple[str, ...]
    """The items still failing the check rules after the re-ask, written as they are:
    approval is blocked until the user fixes them."""
    attempts: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_micro_usd: int | None
    renumbered: tuple[str, ...] = ()
    """``T14 is now T16: the number was taken while planning``, one line per ticket."""
    fixed: tuple[str, ...] = ()
    """What code changed in the planner's screens and dependencies, one line each."""

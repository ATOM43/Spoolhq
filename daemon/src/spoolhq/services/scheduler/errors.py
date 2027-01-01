"""Scheduler errors: an invalid plan, or a status change the table does not allow."""

from dataclasses import dataclass
from typing import Literal

# The planner adds the last twenty-two when it reviews a plan (``services.planner.overview``).
ProblemCode = Literal[
    "unknown_dependency",
    "cycle",
    "duplicate_id",
    "missing_done_when",
    "invalid_ticket",
    "unanchored_criteria",
    "undeclared_interface",
    "invalid_check",
    "unvalidated_checks",
    "ui_spec",
    "stack_changed",
    "setup_ticket",
    "unknown_screen",
    "uncovered_screens",
    "ui_shell",
    "ui_spec_invalid",
    "ui_spec_edited",
    "small_tickets",
    "unmatched_deletions",
    "unrunnable_command",
    "uncovered_part",
    "untested_interface",
    "no_data_value",
    "large_ticket",
    "not_understood",
    "feature_changed",
]


@dataclass(frozen=True)
class PlanProblem:
    """One problem with the plan as a whole, with the ticket ids it is about."""

    code: ProblemCode
    ticket_ids: tuple[str, ...]
    message: str


class SchedulerError(Exception):
    """Base class for scheduler errors; the message is meant for the user."""


class PlanError(SchedulerError):
    """The plan is invalid; ``problems`` lists every problem ``validate_plan`` found."""

    def __init__(self, problems: list[PlanProblem]) -> None:
        lines = "\n".join(f"  {problem.message}" for problem in problems)
        super().__init__(f"the plan has problems:\n{lines}")
        self.problems = problems


class TransitionError(SchedulerError):
    """A ticket cannot move to the requested status; the message says why."""


class TicketLockedError(SchedulerError):
    """The ticket can't be edited while it is running or waiting for approval."""


class TicketEditError(SchedulerError):
    """An edit would break the plan; ``field`` is the part of the request to fix."""

    def __init__(self, message: str, field: str) -> None:
        super().__init__(message)
        self.field = field

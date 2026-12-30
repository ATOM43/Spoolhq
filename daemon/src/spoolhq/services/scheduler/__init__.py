"""Scheduler: the plan as a whole.

Checks the dependency graph (unknown dependencies, cycles, duplicate ids), owns the
table of allowed status changes, picks the ticket that runs next and explains why none
can, and computes the progress figures. Everything here is pure logic over a list of
``Ticket``s except ``apply_transition``, which saves through the tickets store. The
rules are described in ``docs/scheduler.md``.
"""

from spoolhq.core.ids import id_key
from spoolhq.services.scheduler.create import (
    DraftTicket,
    NewTicket,
    TicketProblem,
    TicketProblemCode,
    UiScreens,
    create_ticket,
    create_tickets,
    deletion_warnings,
    screen_problems,
    ticket_files_lock,
    ticket_problems,
    used_ids,
)
from spoolhq.services.scheduler.errors import (
    PlanError,
    PlanProblem,
    ProblemCode,
    SchedulerError,
    TicketEditError,
    TicketLockedError,
    TransitionError,
)
from spoolhq.services.scheduler.graph import validate_plan
from spoolhq.services.scheduler.inputs import (
    STATES,
    WHAT_TO_DO,
    CommittedFiles,
    InputProblem,
    InputState,
    input_problems,
    save_warnings,
)
from spoolhq.services.scheduler.progress import (
    CriticalPath,
    PlanSummary,
    critical_path,
    remaining_hours,
    summary,
)
from spoolhq.services.scheduler.schedule import (
    IdleCode,
    IdleReason,
    all_ready,
    explain_idle,
    next_ready,
    waiting_on,
)
from spoolhq.services.scheduler.transitions import (
    TRANSITIONS,
    TransitionResult,
    apply_transition,
    check_transition,
    edit_ticket,
    parse_status,
    save_ticket_text,
)

__all__ = [
    "STATES",
    "WHAT_TO_DO",
    "CommittedFiles",
    "InputProblem",
    "InputState",
    "input_problems",
    "save_warnings",
    "TRANSITIONS",
    "CriticalPath",
    "IdleCode",
    "IdleReason",
    "DraftTicket",
    "TicketProblemCode",
    "NewTicket",
    "PlanError",
    "PlanProblem",
    "PlanSummary",
    "ProblemCode",
    "SchedulerError",
    "TicketEditError",
    "TicketProblem",
    "TicketLockedError",
    "TransitionError",
    "TransitionResult",
    "UiScreens",
    "apply_transition",
    "check_transition",
    "critical_path",
    "create_ticket",
    "create_tickets",
    "deletion_warnings",
    "edit_ticket",
    "explain_idle",
    "id_key",
    "all_ready",
    "next_ready",
    "parse_status",
    "remaining_hours",
    "save_ticket_text",
    "screen_problems",
    "summary",
    "ticket_files_lock",
    "ticket_problems",
    "used_ids",
    "validate_plan",
    "waiting_on",
]

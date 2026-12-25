"""The plan of a new stack: its first ticket sets the project up, and every other ticket
waits for it. Checked on the planner's answer and again at approval."""

from collections.abc import Iterable, Sequence

from spoolhq.services.projects import Commands
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.stack import NewStack
from spoolhq.services.tickets import Ticket


def describe_new_stack(stack: NewStack, commands: Commands) -> str:
    """The stack for the planner's prompt (untrusted)."""
    lines = [stack.summary, "", "Dependencies:", *(f"- {line}" for line in stack.listed())]
    lines += ["", "Commands:"]
    lines += [f"- {name}: {cmd}" for name, cmd in commands.model_dump().items() if cmd]
    return "\n".join(lines)


def _loose(tickets: Iterable[Ticket], setup: str) -> list[str]:
    """The open tickets that don't depend on ``setup``, directly or through another one."""
    open_ = [t for t in tickets if t.meta.status != "done" and t.id != setup]
    behind = {setup}
    while more := {t.id for t in open_ if t.id not in behind and behind & set(t.meta.depends_on)}:
        behind |= more
    return [t.id for t in open_ if t.id not in behind]


def setup_errors(new: Sequence[Ticket], kept: Sequence[Ticket], setup: str) -> list[str]:
    """What the planner has to change. A kept ticket is the user's, so it is no error here."""
    ids = {ticket.id for ticket in new}
    errors = [
        f"{setup}: sets the project up, so it can't depend on another ticket"
        for ticket in new
        if ticket.id == setup and ticket.meta.depends_on
    ]
    return errors + [
        f"{ticket_id}: must depend on {setup}, which sets the project up, directly or not"
        for ticket_id in _loose([*new, *kept], setup)
        if ticket_id in ids
    ]


def setup_problems(tickets: Sequence[Ticket], setup: str) -> list[PlanProblem]:
    """What stops a new stack's plan from being approved."""
    if all(ticket.id != setup for ticket in tickets):
        message = f"{setup}, the ticket that sets the project up, is gone. Generate the plan again"
        return [PlanProblem("setup_ticket", (), message)]
    return [
        PlanProblem(
            "setup_ticket",
            (ticket_id,),
            f"{ticket_id} doesn't depend on {setup}, which sets the project up;"
            f" add {setup} to its depends_on",
        )
        for ticket_id in _loose(tickets, setup)
    ]

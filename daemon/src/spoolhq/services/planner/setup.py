"""The plan of a new stack, or of existing code without a test command: its first ticket sets
the project up, and every other ticket waits for it. Checked on the planner's answer and again
at approval."""

import json
from collections.abc import Iterable, Mapping, Sequence

from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.stack import PlannedStack
from spoolhq.services.tickets import Ticket


def describe_stack(planned: PlannedStack) -> str:
    """The stack for the planner's prompt (untrusted)."""
    stack, code = planned.choice.stack, planned.choice.code
    if stack is None:
        return ""
    lines = [stack.summary, ""]
    if code is not None:
        lines = [f"The code is there already: {stack.summary}", ""]
        lines += ["Manifests:", *(f"- {json.dumps(m.path)}" for m in code.manifests), ""]
    lines += ["Packages to add:" if code else "Dependencies:"]
    lines += [*(f"- {line}" for line in stack.listed()), "", "Commands:"]
    for name, command in planned.settings.commands.model_dump().items():
        added = " (the first ticket adds it)" if code and name in code.missing else ""
        lines += [f"- {name}: {command}{added}"] if command else []
    return "\n".join(lines)


def behind(needs: Mapping[str, set[str]], root: str) -> set[str]:
    """``root`` and every ticket of ``needs`` (id → what it depends on) that depends on it,
    directly or through another one."""
    found = {root}
    while more := {t for t, deps in needs.items() if t not in found and found & deps}:
        found |= more
    return found


def _loose(tickets: Iterable[Ticket], setup: str) -> list[str]:
    """The open tickets that don't depend on ``setup``, directly or through another one."""
    needs = {t.id: set(t.meta.depends_on) for t in tickets if t.meta.status != "done"}
    waiting = behind(needs, setup)
    return [ticket_id for ticket_id in needs if ticket_id not in waiting]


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

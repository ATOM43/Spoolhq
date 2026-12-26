"""Warnings about a draft plan's size, its ``allow_deletions`` and the commands its items name:
never blocking approval."""

import json
from collections.abc import Collection, Sequence
from pathlib import Path

from spoolhq.services.planner.commands import unrunnable_warnings
from spoolhq.services.planner.store import PLAN_FILE, UNMATCHED
from spoolhq.services.projects import Commands
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket

SMALL_TICKET_H = 4
FEW_TICKETS = 3


def _small_tickets(drafts: Sequence[Ticket], setup: str | None) -> list[PlanProblem]:
    """One ``small_tickets`` for a plan of many small tickets; ``setup`` doesn't count."""
    hours = [ticket.meta.estimate_h for ticket in drafts if ticket.id != setup]
    if len(hours) <= FEW_TICKETS or sum(hours) / len(hours) >= SMALL_TICKET_H:
        return []
    message = (
        f"{len(hours)} tickets, {round(sum(hours) / len(hours), 1):g} h on average."
        " Fewer, larger tickets cost less: each one pays for its own session, checks and review"
    )
    return [PlanProblem("small_tickets", (), message)]


def _unmatched_deletions(drafts: Sequence[Ticket], workspace: Path) -> list[PlanProblem]:
    """An ``unmatched_deletions`` for each draft that still has an entry which matched no
    file when the plan was made (``plan.json``)."""
    try:
        plan = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
        found: dict[str, Collection[str]] = dict(plan.get(UNMATCHED) or {})
    except (OSError, ValueError, AttributeError, TypeError):
        return []
    warnings = []
    for ticket in drafts:
        if globs := [g for g in ticket.meta.allow_deletions if g in found.get(ticket.id, ())]:
            message = (
                f"{ticket.id}: allow_deletions matched no file when the plan was made:"
                f" {', '.join(map(repr, globs))}"
            )
            warnings.append(PlanProblem("unmatched_deletions", (ticket.id,), message))
    return warnings


def draft_warnings(
    tickets: Sequence[Ticket], workspace: Path, setup: str | None, commands: Commands
) -> list[PlanProblem]:
    """``setup`` is the ticket that sets a new stack up."""
    drafts = [ticket for ticket in tickets if ticket.meta.status == "draft"]
    return [
        *_small_tickets(drafts, setup),
        *_unmatched_deletions(drafts, workspace),
        *unrunnable_warnings(drafts, commands),
    ]

"""Warnings about a draft plan's size, its ``allow_deletions``, the commands its items name and
what the comparison with the task found: never blocking approval."""

import json
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any

from spoolhq.services.planner.commands import unrunnable_warnings
from spoolhq.services.planner.model import NotBuilt, Understood
from spoolhq.services.planner.store import (
    EXPECTED_LINES,
    NOT_BUILT,
    PLAN_FILE,
    UNDERSTOOD,
    UNMATCHED,
    WARNINGS,
    recorded_hashes,
    sha256,
)
from spoolhq.services.projects import Commands
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket
from spoolhq.services.tickets.errors import TICKETS_DIR

SMALL_TICKET_LINES = 200
SMALL_TICKET_H = 4
"""For a plan whose tickets don't all have ``expected_lines``."""
FEW_TICKETS = 3


def _plan(workspace: Path) -> dict[str, Any]:
    """``plan.json``; empty when it can't be read."""
    try:
        plan = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return plan if isinstance(plan, dict) else {}


def _small_tickets(
    drafts: Sequence[Ticket], workspace: Path, setup: str | None
) -> list[PlanProblem]:
    """One ``small_tickets`` for a plan of many small tickets; ``setup`` doesn't count."""
    counted = [ticket for ticket in drafts if ticket.id != setup]
    if len(counted) <= FEW_TICKETS:
        return []
    found = _plan(workspace).get(EXPECTED_LINES)
    sizes = found if isinstance(found, dict) else {}
    lines = [n for ticket in counted if isinstance(n := sizes.get(ticket.id), int)]
    if len(lines) == len(counted):
        average = sum(lines) / len(lines)
        small, size = average < SMALL_TICKET_LINES, f"{average:.0f} changed lines"
    else:
        average = sum(ticket.meta.estimate_h for ticket in counted) / len(counted)
        small, size = average < SMALL_TICKET_H, f"{round(average, 1):g} h"
    if not small:
        return []
    message = (
        f"{len(counted)} tickets, {size} on average."
        " Fewer, larger tickets cost less: each one pays for its own session, checks and review"
    )
    return [PlanProblem("small_tickets", (), message)]


def _unmatched_deletions(drafts: Sequence[Ticket], workspace: Path) -> list[PlanProblem]:
    """An ``unmatched_deletions`` for each draft that still has an entry which matched no
    file when the plan was made (``plan.json``)."""
    try:
        found: dict[str, Collection[str]] = dict(_plan(workspace).get(UNMATCHED) or {})
    except (ValueError, TypeError):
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


def _current(drafts: Sequence[Ticket], workspace: Path) -> bool:
    """Whether one of the plan's tickets is still a draft."""
    return not recorded_hashes(workspace).keys().isdisjoint(ticket.id for ticket in drafts)


def _stored(
    drafts: Sequence[Ticket], workspace: Path, key: str, fields: Collection[str]
) -> list[dict[str, Any]]:
    """The list ``plan.json`` has under ``key``, while one of its tickets is a draft; an entry
    with other ``fields`` is left out."""
    if not _current(drafts, workspace):
        return []
    found = _plan(workspace).get(key)
    entries = found if isinstance(found, list) else []
    return [e for e in entries if isinstance(e, dict) and e.keys() == set(fields)]


def _unedited(drafts: Sequence[Ticket], workspace: Path) -> set[str]:
    """The drafts that are still as the planner wrote them."""
    recorded = recorded_hashes(workspace)
    found = set()
    for ticket in drafts:
        try:
            current = sha256((workspace / TICKETS_DIR / ticket.file_name).read_bytes())
        except OSError:
            continue
        if recorded.get(ticket.id) == current:
            found.add(ticket.id)
    return found


def _task_warnings(drafts: Sequence[Ticket], workspace: Path) -> list[PlanProblem]:
    """What the comparison with the task left; a ticket's own goes when the user edits it."""
    stored = _stored(drafts, workspace, WARNINGS, ("code", "ticket", "message", "text"))
    unedited = _unedited(drafts, workspace) if stored else set()
    return [
        PlanProblem(
            entry["code"],
            (entry["ticket"],) if entry["ticket"] else (),
            f'{entry["message"]}: "{entry["text"]}"' if entry["text"] else entry["message"],
        )
        for entry in stored
        if entry["ticket"] is None or entry["ticket"] in unedited
    ]


def not_built(tickets: Sequence[Ticket], workspace: Path) -> tuple[NotBuilt, ...]:
    """The parts of the task that the draft plan leaves out, with the planner's reasons."""
    drafts = [ticket for ticket in tickets if ticket.meta.status == "draft"]
    fields = ("part", "text", "why", "note")
    return tuple(NotBuilt(**entry) for entry in _stored(drafts, workspace, NOT_BUILT, fields))


def understood(tickets: Sequence[Ticket], workspace: Path) -> tuple[Understood, ...]:
    """How the planner read the task of the draft plan, its own assumptions first."""
    drafts = [ticket for ticket in tickets if ticket.meta.status == "draft"]
    entries = [
        Understood(**entry)
        for entry in _stored(drafts, workspace, UNDERSTOOD, ("text", "kind", "parts"))
        if isinstance(entry["parts"], dict)
    ]
    return tuple(sorted(entries, key=lambda entry: entry.kind != "assumed"))


def _not_understood(drafts: Sequence[Ticket], workspace: Path) -> list[PlanProblem]:
    """A note when the planner was asked how it read the task and gave nothing usable."""
    if _plan(workspace).get(UNDERSTOOD) != [] or not _current(drafts, workspace):
        return []
    message = "The planner didn't say how it understood the task. Check the tickets against it"
    return [PlanProblem("not_understood", (), message)]


def draft_warnings(
    tickets: Sequence[Ticket], workspace: Path, setup: str | None, commands: Commands
) -> list[PlanProblem]:
    """``setup`` is the ticket that sets a new stack up."""
    drafts = [ticket for ticket in tickets if ticket.meta.status == "draft"]
    return [
        *_small_tickets(drafts, workspace, setup),
        *_unmatched_deletions(drafts, workspace),
        *unrunnable_warnings(drafts, commands),
        *_task_warnings(drafts, workspace),
        *_not_understood(drafts, workspace),
    ]

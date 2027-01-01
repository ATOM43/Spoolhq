"""Reading and checking the planner's ``<plan>`` block: pure and deterministic.

The last ``<plan>`` block in the final message is parsed as JSON and validated with
Pydantic; then the ids are checked against the tickets that already exist, each ticket
is rendered as a draft file and parsed back through the tickets store, and the combined
graph (kept tickets plus the new plan) goes through the scheduler's plan validation.
"""

import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from spoolhq.core.ids import TICKET_ID_RE, brief_kind, id_key
from spoolhq.services.notes import ROOT, NotesHome
from spoolhq.services.planner.checks import item_problems
from spoolhq.services.planner.commands import unrunnable_items
from spoolhq.services.planner.model import InvalidPlan, PlannedTicket, PlanNotes, PlanOutput
from spoolhq.services.planner.screens import assign_screens, uncovered_error
from spoolhq.services.planner.setup import setup_errors
from spoolhq.services.planner.store import (
    Existing,
    done_when_items,
    draft_file_name,
    render_draft,
)
from spoolhq.services.planner.task_checks import Task, ask, check_task
from spoolhq.services.scheduler import validate_plan
from spoolhq.services.stack import CodeStack, NewStack, code_scope, setup_scope
from spoolhq.services.tickets import Ticket, TicketValidationError, parse_ticket, unmatched_globs
from spoolhq.services.uispec import UiSpec

_BLOCK_RE = re.compile(r"<plan>(.*?)</plan>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"\A```[A-Za-z]*\n(.*)\n```\Z", re.DOTALL)


def next_id(existing: Existing) -> str:
    """The first id after every ticket that exists now (``T01`` for an empty project)."""
    ids = [ticket.id for ticket in (*existing.kept, *existing.replaceable)]
    number = max((id_key(ticket_id)[0] for ticket_id in ids), default=0) + 1
    return f"T{number:02d}"


def _where(loc: tuple[int | str, ...], raw: Any) -> str:
    """``T05: estimate_h`` for an error inside a ticket that has a readable id."""
    parts = [str(part) for part in loc]
    if len(loc) >= 2 and loc[0] == "tickets" and isinstance(loc[1], int):
        try:
            ticket_id = raw["tickets"][loc[1]]["id"]
        except (KeyError, IndexError, TypeError):
            ticket_id = None
        if isinstance(ticket_id, str) and TICKET_ID_RE.fullmatch(ticket_id):
            return ": ".join([ticket_id, ".".join(parts[2:])]) if loc[2:] else ticket_id
    return ".".join(parts) or "plan"


def parse_plan(final_text: str) -> PlanOutput:
    """The last ``<plan>`` block in ``final_text``; raises InvalidPlan listing every problem."""
    blocks = _BLOCK_RE.findall(final_text)
    if not blocks:
        raise InvalidPlan(["no <plan> block in the final message"])
    text = blocks[-1].strip()
    fence = _FENCE_RE.match(text)
    if fence:
        text = fence[1].strip()
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InvalidPlan([f"the <plan> block is not valid JSON: {exc}"]) from None
    try:
        # From the JSON text: strict mode accepts JSON arrays as tuples only there.
        return PlanOutput.model_validate_json(text)
    except ValidationError as exc:
        raise InvalidPlan(
            [f"{_where(err['loc'], raw)}: {err['msg']}" for err in exc.errors()]
        ) from None


@dataclass(frozen=True)
class CheckedPlan:
    drafts: dict[str, str]
    """File name → text of each draft file, in id order."""
    tickets: tuple[Ticket, ...]
    """The drafts as parsed by the tickets store, in id order."""
    rejected: tuple[str, ...] = ()
    """``T05: item 2 "…": why`` for each item whose check is missing or wrong, or whose
    text names what no change can show (``checks.item_problems``)."""
    setup: str | None = None
    """The ticket that sets the project up."""
    fixed: tuple[str, ...] = ()
    """What ``assign_screens`` changed, one line each."""
    asked: tuple[str, ...] = ()
    """What to ask about once, in a plan that is fine otherwise: screens that no ticket
    names, ``unmatched``, items that name a command nobody runs, and ``notes``."""
    unmatched: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """Ticket id → its ``allow_deletions`` that match no file."""
    notes: PlanNotes = field(default_factory=PlanNotes)
    """What the comparison with the task found."""

    @property
    def left(self) -> tuple[int, int]:
        """How many problems it has that are only asked about: those of the tickets first, so
        that a poor ``understood`` never costs the better tickets."""
        misread = self.notes.misread
        extra = sum(note.count - 1 for note in self.notes.warnings)
        return len(self.asked) - len(misread) + extra, sum(note.count for note in misread)


def _id_errors(output: PlanOutput, existing: Existing) -> list[str]:
    kept = {ticket.id for ticket in existing.kept}
    reusable = {ticket.id for ticket in existing.replaceable}
    first = next_id(existing)
    errors: list[str] = []
    seen: set[str] = set()
    for planned in output.tickets:
        ticket_id = planned.id
        if ticket_id in seen:
            errors.append(f"{ticket_id}: the id appears more than once")
        elif ticket_id in kept:
            errors.append(f"{ticket_id}: the id belongs to a kept ticket")
        elif ticket_id not in reusable and id_key(ticket_id) < id_key(first):
            errors.append(f"{ticket_id}: new ids continue from {first}")
        seen.add(ticket_id)
    return errors


def _unmatched(
    planned: Sequence[PlannedTicket], files: Sequence[str]
) -> dict[str, tuple[str, ...]]:
    found = {
        ticket.id: tuple(g for g in ticket.allow_deletions if unmatched_globs([g], files))
        for ticket in planned
    }
    return {ticket_id: globs for ticket_id, globs in found.items() if globs}


def _after_kept(planned: Sequence[PlannedTicket], kept: Sequence[Ticket]) -> list[PlannedTicket]:
    """The tickets in the phases after the highest kept one: the plan's own stages count from
    there, whatever number it began with."""
    first = min(ticket.phase for ticket in planned)
    start = max((ticket.meta.phase for ticket in kept), default=-1) + 1
    return [t.model_copy(update={"phase": start + t.phase - first}) for t in planned]


def check_plan(
    output: PlanOutput,
    existing: Existing,
    test_command: str,
    *,
    gates: Collection[str],
    home: NotesHome = ROOT,
    new_stack: NewStack | None = None,
    code: CodeStack | None = None,
    kept_setup: str | None = None,
    ui_spec: UiSpec | None = None,
    files: Sequence[str] | None = None,
    commands: Iterable[str] | None = None,
    task: Task | None = None,
    feature: str | None = None,
) -> CheckedPlan:
    """Check ``output`` against the tickets that exist; raises InvalidPlan listing every
    problem but the items' checks, which ``rejected`` lists for a project with ``gates``.
    New ids may reuse the ids of the drafts being replaced; any other id must come after
    the highest existing one. With a ``new_stack`` the first ticket sets it up: it gets
    SpoolHQ's fixed scope, and every other one must depend on it; ``code`` is the existing code
    that it does that in. ``kept_setup`` is a kept
    ticket that does it already. The tickets' screens are checked against ``ui_spec``, and
    their ``allow_deletions`` against ``files``, None when those aren't known. ``commands`` are
    the project's declared ones, for the items that name one (None: not checked). The plan is
    compared with ``task`` when it is given. The tickets of a ``feature`` say so, and come in
    phases after every kept ticket's."""
    errors = _id_errors(output, existing)
    drafts: dict[str, str] = {}
    tickets: list[Ticket] = []
    ordered = sorted(output.tickets, key=lambda planned: id_key(planned.id))
    setup = (kept_setup or ordered[0].id) if new_stack else None
    bug = feature is not None and brief_kind(feature) == "bug"
    assigned = assign_screens(
        ordered, existing.kept, ui_spec, setup if kept_setup is None else None, bug=bug
    )
    ordered = list(assigned.tickets)
    if feature is not None:
        ordered = _after_kept(ordered, existing.kept)
    unmatched = _unmatched(ordered, files) if files is not None else {}
    asked = [uncovered_error(assigned.uncovered)] if assigned.uncovered else []
    asked += [
        f"{ticket_id}: allow_deletions: {', '.join(map(repr, globs))} matches no file; take the"
        " path from a real file, or leave the entry out. A file that an earlier ticket creates"
        " may stay"
        for ticket_id, globs in unmatched.items()
    ]
    if commands is not None:
        declared = list(commands)
        asked += [
            f"{planned.id} {problem}"
            for planned in ordered
            for problem in unrunnable_items([item.text for item in planned.done_when], declared)
        ]
    notes = check_task(task, output, ordered, existing.kept, test_command) if task else PlanNotes()
    asked += map(ask, (*notes.warnings, *notes.misread))
    # Listed with the other errors, since only one more answer is asked for.
    late_errors = [*assigned.errors, *asked]
    if new_stack and kept_setup is None:
        fixed = code_scope(new_stack, code) if code else setup_scope(new_stack)
        scope = (*ordered[0].scope, *fixed)
        ordered[0] = ordered[0].model_copy(update={"scope": scope})
    for planned in ordered:
        name, text = draft_file_name(planned), render_draft(planned, test_command, feature)
        try:
            tickets.append(parse_ticket(text, name))
        except TicketValidationError as exc:
            errors.extend(exc.errors)
            continue
        drafts[name] = text
    if errors:
        raise InvalidPlan(errors + late_errors)

    new_ids = {ticket.id for ticket in tickets}
    dropped = {ticket.id for ticket in existing.replaceable} - new_ids
    reported: set[tuple[str, ...]] = set()
    for ticket in existing.kept:
        for dep in ticket.meta.depends_on:
            if dep in dropped:
                errors.append(f"{ticket.id} is kept and depends on {dep}, which the new plan drops")
                reported.add((ticket.id, dep))
    for problem in validate_plan([*existing.kept, *tickets]):
        if problem.ticket_ids not in reported:
            errors.append(problem.message)
    if setup is not None:
        errors += setup_errors(tickets, existing.kept, setup)
    if errors or assigned.errors:
        raise InvalidPlan(errors + late_errors)
    rejected = [
        f"{planned.id}: {problem}"
        for planned in ordered
        for problem in item_problems(done_when_items(planned, test_command), gates, home)
    ]
    return CheckedPlan(
        drafts,
        tuple(tickets),
        tuple(rejected),
        setup,
        assigned.fixed,
        tuple(asked),
        unmatched,
        notes,
    )

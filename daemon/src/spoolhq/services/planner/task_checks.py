"""A plan compared with its task: every part is covered and every declared route has an item.

Whatever fails is asked about once and then shown (``PlanNote``); it never costs a plan.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from spoolhq.services.planner.interface_items import untested_interface
from spoolhq.services.planner.model import PlannedTicket, PlanNote, PlanNotes, PlanOutput
from spoolhq.services.planner.store import done_when_items
from spoolhq.services.planner.task_parts import Part, check_coverage
from spoolhq.services.tickets import Ticket

HINTS = {
    "uncovered_part": (
        "give each part one coverage entry, with the numbers of the items that prove it, or no"
        " items and a why: context, person or out_of_scope, the last two with a note"
    ),
    "untested_interface": 'write a "Done when" item that uses it, such as `GET /path?name=value`',
}


@dataclass(frozen=True)
class Task:
    """What a plan is compared with."""

    parts: tuple[Part, ...]


def ask(note: PlanNote) -> str:
    """The note as the question to the planner."""
    about = f' ("{note.text}")' if note.text else ""
    return f"{note.message}{about}; {HINTS[note.code]}"


def check_task(
    task: Task,
    output: PlanOutput,
    planned: Sequence[PlannedTicket],
    kept: Sequence[Ticket],
    test_command: str,
) -> PlanNotes:
    """``planned`` are the output's tickets as they will be written."""
    test_item = f"`{test_command}` passes"
    items = {ticket.id: [item.text for item in ticket.done_when] for ticket in kept}
    notes: list[PlanNote] = []
    for ticket in planned:
        items[ticket.id] = [text for text, _ in done_when_items(ticket, test_command)]
        own = [text for text in items[ticket.id] if text != test_item]
        notes += [
            PlanNote("untested_interface", ticket.id, f"{ticket.id}: {problem}")
            for problem in untested_interface(ticket.interface or (), own)
        ]
    uncovered, not_built = check_coverage(output.coverage, task.parts, items, test_item)
    return PlanNotes((*uncovered, *notes), tuple(not_built))

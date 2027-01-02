"""A plan compared with its task: every part is covered, every declared route has an item,
tickets that read the data have a value from it, none is too large, and the plan says how it
read the task.

Whatever fails is asked about once and then shown (``PlanNote``); it never costs a plan.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from spoolhq.services.planner.data_values import lacks_data_value
from spoolhq.services.planner.evidence import DataFile
from spoolhq.services.planner.interface_items import untested_interface
from spoolhq.services.planner.model import PlannedTicket, PlanNote, PlanNotes, PlanOutput
from spoolhq.services.planner.store import done_when_items
from spoolhq.services.planner.task_parts import Part, check_coverage
from spoolhq.services.planner.understood import check_understood
from spoolhq.services.tickets import Ticket

HINTS = {
    "uncovered_part": (
        "give each part one coverage entry, with the numbers of the items that prove it, or no"
        " items and a why: context, person or out_of_scope, the last two with a note"
    ),
    "untested_interface": 'write a "Done when" item that uses it, such as `GET /path?name=value`',
    "no_data_value": (
        "name one, such as a row count or a column's smallest or largest value, or say in"
        " needs_examples why none applies"
    ),
    "large_ticket": (
        "split it where one part works when it is merged alone, and keep every check; leave it"
        " only when there is no such place"
    ),
    "not_understood": (
        "give 3 to 10 entries, each with a text of one line and at most 200 characters, the kind"
        " stated or assumed, and the parts it rests on"
    ),
}


@dataclass(frozen=True)
class Task:
    """What a plan is compared with."""

    spec: str
    parts: tuple[Part, ...]
    files: Mapping[str, DataFile]
    """The sample data the planner was shown."""
    max_ticket_lines: int
    """The most changed lines, without tests, that aren't asked about."""
    first: str = ""
    """The heading whose parts the first item of a ticket has to cover."""


def ask(note: PlanNote) -> str:
    """The note as the question to the planner, without the task's untrusted words: the prompt
    has them in its data blocks."""
    return f"{note.message}; {HINTS[note.code]}"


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
        if data := lacks_data_value(ticket, own, task.files, task.spec):
            message = f"{ticket.id} reads {data}, but no item has a number from there"
            notes.append(PlanNote("no_data_value", ticket.id, f"{message} that the task lacks"))
        if (ticket.expected_lines or 0) > task.max_ticket_lines:
            message = f"{ticket.id} expects {ticket.expected_lines:,} changed lines"
            message += f", more than {task.max_ticket_lines:,}"
            notes.append(PlanNote("large_ticket", ticket.id, message))
    uncovered, not_built = check_coverage(
        output.coverage, task.parts, items, test_item, first=task.first
    )
    misread, understood = check_understood(output.understood, task.parts)
    sizes = {ticket.id: ticket.expected_lines for ticket in planned if ticket.expected_lines}
    return PlanNotes((*uncovered, *notes), tuple(not_built), understood, misread, sizes)

"""``unanchored_criteria``: a generated ticket that names no concrete value in its "Done
when" and gives no reason why none applies.

The planner must give every ticket one or the other: a "Done when" item with a literal,
or a non-empty ``needs_examples`` saying why no value applies. Nothing guesses which
tickets need values. A ticket file without a ``needs_examples`` key (hand-written, or
older than the rule) is exempt.

A literal is a number not glued to a word, a quoted string, or a backtick or bold span;
a ticket id (``T05``) never counts. It never blocks approval.

``undeclared_interface`` (T83) is the same shape: a generated ticket with no non-empty
``## Interface`` section, which names the routes and commands it adds or says it has no
external interface. It never blocks approval either.
"""

import re
from collections.abc import Sequence

from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket

# A number not glued to a word (``19.9``, ``+2.1``, ``200``; not ``T05`` or ``rev1``).
_NUMBER_RE = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?!\w)")
# A "double", 'single' (not an apostrophe), “curly”, `backtick` or **bold** span.
_SPAN_RE = re.compile(r"\"([^\"]+)\"|(?<!\w)'([^'\n]+)'(?!\w)|“([^”]+)”|`([^`]+)`|\*\*([^*]+)\*\*")
_TICKET_ID_RE = re.compile(r"T\d{2,3}")
# The body of an ``## Interface`` section, up to the next heading.
_INTERFACE_RE = re.compile(
    r"^ {0,3}#{1,6}[ \t]+interface[ \t]*#*[ \t]*$(.*?)(?=^ {0,3}#{1,6}[ \t]|\Z)",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)
NO_INTERFACE = "No external interface."
"""The item a draft's ``## Interface`` section carries when the planner declared none."""
_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
# A word that stands for a value in a declared command: <dir>, [--flag X], {id}, ….
_PLACEHOLDER_RE = re.compile(r"[<\[{…]|\.\.\.")
# The test-command item every ticket ends with: "`<command>` passes".
_TEST_ITEM_RE = re.compile(r"^`[^`]+` passes$")


def literal_numbers(text: str) -> set[str]:
    """Every number not glued to a word in ``text``, as written."""
    return set(_NUMBER_RE.findall(text))


def has_literal(text: str) -> bool:
    if _NUMBER_RE.search(text):
        return True
    spans = ("".join(match.groups(default="")).strip() for match in _SPAN_RE.finditer(text))
    return any(span and not _TICKET_ID_RE.fullmatch(span) for span in spans)


def is_test_item(text: str) -> bool:
    """The test-command item every generated ticket ends with (`` `just test` passes``)."""
    return bool(_TEST_ITEM_RE.match(text.strip()))


def unanchored(done_when: Sequence[str], needs_examples: str | None) -> bool:
    """True when no item but the test-command one has a literal and ``needs_examples``
    gives no reason; a ticket with no items is ``missing_done_when``'s problem."""
    items = [item for item in done_when if not is_test_item(item)]
    return bool(done_when) and not needs_examples and not any(map(has_literal, items))


def ticket_unanchored(ticket: Ticket) -> bool:
    """``unanchored`` for a ticket file. A file with no ``needs_examples`` key predates
    the rule or was written by hand, and is exempt; generated drafts always carry it."""
    needs = ticket.meta.needs_examples
    return needs is not None and unanchored([item.text for item in ticket.done_when], needs)


def criteria_warnings(tickets: Sequence[Ticket]) -> list[PlanProblem]:
    """An ``unanchored_criteria`` problem for each open unanchored ticket. These never
    block approval."""
    return [
        PlanProblem(
            "unanchored_criteria",
            (ticket.id,),
            f"{ticket.id}: no 'Done when' item names a concrete value and no reason is given",
        )
        for ticket in tickets
        if ticket.meta.status != "done" and ticket_unanchored(ticket)
    ]


def ticket_undeclared(ticket: Ticket) -> bool:
    """A generated ticket (``needs_examples`` key, as for ``unanchored_criteria``) whose
    body has no non-empty ``## Interface`` section."""
    if ticket.meta.needs_examples is None:
        return False
    # shortcut: a heading inside a fenced block still counts; fine for ticket bodies.
    return not any(section.strip() for section in _INTERFACE_RE.findall(ticket.text))


def interface_commands(ticket: Ticket) -> list[str]:
    """The commands the ticket's ``## Interface`` section declares, each cut before its
    first placeholder or its ``→``: ``uv run app import <dir> → …`` declares
    ``uv run app import``. Only a line's first backtick span counts; HTTP routes and
    anything shorter than two words are left out, so a declaration can't allow a bare
    program."""
    commands: list[str] = []
    for section in _INTERFACE_RE.findall(ticket.text):
        for line in section.splitlines():
            span = re.search(r"`([^`]+)`", line)  # prose lines declare nothing
            words = re.split(r"→|->", span[1])[0].split() if span else []
            if not words or words[0] in _HTTP_METHODS:
                continue
            cut = next((i for i, w in enumerate(words) if _PLACEHOLDER_RE.search(w)), len(words))
            if cut >= 2:
                commands.append(" ".join(words[:cut]))
    return commands


def interface_warnings(tickets: Sequence[Ticket]) -> list[PlanProblem]:
    """An ``undeclared_interface`` problem for each open generated ticket that declares no
    interface, naming it by its title. These never block approval."""
    return [
        PlanProblem(
            "undeclared_interface",
            (ticket.id,),
            f"{ticket.id} · {ticket.meta.title}: no interface declared; name its routes and"
            " commands under '## Interface', or write 'No external interface.'",
        )
        for ticket in tickets
        if ticket.meta.status != "done" and ticket_undeclared(ticket)
    ]

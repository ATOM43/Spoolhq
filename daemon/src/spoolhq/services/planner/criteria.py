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
from collections.abc import Iterator, Sequence
from typing import NamedTuple

from spoolhq.services.gates import split_args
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
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
# A word that stands for a value in a declared command: <dir>, [--flag X], {id}, ….
PLACEHOLDER_RE = re.compile(r"[<\[{…]|\.\.\.")
# A declared response that is a list: ``→ [...]`` or ``→ 200 [...]``.
_LIST_RE = re.compile(r"\s*(?:\d{3}\s*)?\[")
# A number the ticket fixes as an id: in a path (``/api/x/15``) or after ``id`` (``id 15``).
_FIXED_ID_RE = re.compile(r"(?:/|\bid\s+)(\d+)(?![\w.])", re.IGNORECASE)
# The test-command item every ticket ends with: "`<command>` passes".
_TEST_ITEM_RE = re.compile(r"^`[^`]+`(?: |\s*\n\s*)passes$")


def literal_numbers(text: str) -> set[str]:
    """Every number not glued to a word in ``text``, as written."""
    return set(_NUMBER_RE.findall(text))


def fixed_ids(text: str) -> set[str]:
    """Each number ``text`` fixes as an id: in a path or right after the word ``id``. A
    number elsewhere (``threshold_mm 15``) is a value, not an id."""
    return set(_FIXED_ID_RE.findall(text))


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


class DeclaredCommands(NamedTuple):
    """What a ticket's ``## Interface`` declares as commands: ``exact``, each usable as a
    case only token for token, and ``unusable``, each declaration left out with why."""

    exact: list[list[str]]
    unusable: list[tuple[str, str]]
    """``(declaration, why it can't be a case)``."""


EXACT_NEEDED = "the interface must name the exact command for it to be checkable"


def _interface_spans(ticket: Ticket) -> Iterator[str]:
    """Each ``## Interface`` line's first backtick span; prose lines declare nothing."""
    for section in _INTERFACE_RE.findall(ticket.text):
        for line in section.splitlines():
            if span := re.search(r"`([^`]+)`", line):
                yield span[1]


def interface_commands(ticket: Ticket) -> DeclaredCommands:
    """The commands the ticket's ``## Interface`` section declares, each the span before
    its ``→`` split once with ``split_args``. A case may run one only when its ``argv``
    equals it token for token: never a prefix, which ``uv run <script>`` would turn into
    ``uv run`` and so into any program. A declaration with a placeholder (``<x>``,
    ``{x}``, ``[x]``, ``…``) or an unbalanced quote is unusable, with why; HTTP routes and
    spans under two words are left out, so a declaration can't allow a bare program."""
    exact: list[list[str]] = []
    unusable: list[tuple[str, str]] = []
    for span in _interface_spans(ticket):
        command = re.split(r"→|->", span)[0].strip()
        words = command.split()
        if len(words) < 2 or words[0] in HTTP_METHODS:
            continue
        if PLACEHOLDER_RE.search(command):
            unusable.append((command, f"`{command}` has a placeholder; {EXACT_NEEDED}"))
            continue
        try:
            exact.append(split_args(command))
        except ValueError as exc:
            why = f"`{command}` was skipped: it can't be split into words ({exc})"
            unusable.append((command, why))
    return DeclaredCommands(exact, unusable)


def list_routes(ticket: Ticket) -> list[tuple[str, str]]:
    """Each ``(method, path)`` the ``## Interface`` declares to return a list:
    ``GET /api/projects → 200 [{id, name}]``."""
    routes: list[tuple[str, str]] = []
    for span in _interface_spans(ticket):
        route, *returns = re.split(r"→|->", span, maxsplit=1)
        words = route.split()
        if len(words) >= 2 and words[0] in HTTP_METHODS and _LIST_RE.match("".join(returns)):
            routes.append((words[0], words[1].split("?")[0]))
    return routes


def route_matches(declared: str, path: str) -> bool:
    """Whether ``path`` is the ``declared`` one, a declared segment with a placeholder
    (``{id}``, ``<id>``, ``:id``) matching any one segment."""
    segments, actual = declared.split("/"), path.split("/")
    return len(segments) == len(actual) and all(
        d == a or d.startswith(":") or PLACEHOLDER_RE.search(d)
        for d, a in zip(segments, actual, strict=True)
    )


def returns_list(routes: Sequence[tuple[str, str]], method: str, path: str) -> bool:
    """Whether ``method path`` (a case's step) is one of ``routes``."""
    path = path.split("?")[0]
    return any(m == method and route_matches(declared, path) for m, declared in routes)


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

"""``unanchored_criteria``: a ticket whose scope names something the project's evidence
covers, but whose "Done when" names no concrete value.

Flagged only when both hold: the evidence inventory is non-empty, and the ticket's scope
names one of its terms (``evidence.Source.terms``: the sample-data folder, a file's
path, name or stem, a column header or key, a test file or the module it tests). With no
evidence nothing is flagged: there is no value to anchor to and nothing to do about it.

A value is a number not glued to a word, a quoted string, or a backtick or bold span; a
ticket id (``T05``) never counts. It is a prompt for the reviewer, never a proof, and it
never blocks approval.
"""

import re
from collections.abc import Iterable, Sequence

from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket

# A number not glued to a word (``19.9``, ``+2.1``, ``200``; not ``T05`` or ``rev1``).
_NUMBER_RE = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?!\w)")
# A "double", 'single' (not an apostrophe), “curly”, `backtick` or **bold** span.
_SPAN_RE = re.compile(r"\"([^\"]+)\"|(?<!\w)'([^'\n]+)'(?!\w)|“([^”]+)”|`([^`]+)`|\*\*([^*]+)\*\*")
_TICKET_ID_RE = re.compile(r"T\d{2,3}")
# The test-command item every ticket ends with: "`<command>` passes".
_TEST_ITEM_RE = re.compile(r"^`[^`]+` passes$")
_DONE_HEADING = "## done when"


def has_literal(text: str) -> bool:
    if _NUMBER_RE.search(text):
        return True
    spans = ("".join(match.groups(default="")).strip() for match in _SPAN_RE.finditer(text))
    return any(span and not _TICKET_ID_RE.fullmatch(span) for span in spans)


def names_term(scope: str, terms: Iterable[str]) -> bool:
    """Whether ``scope`` names one of ``terms``, case-insensitively, as a whole word or
    path (a trailing plural ``s`` allowed)."""
    return any(
        re.search(rf"(?<![\w.-]){re.escape(term)}s?(?![\w-])", scope, re.IGNORECASE)
        for term in terms
    )


def unanchored(scope: str, done_when: Sequence[str], terms: Iterable[str]) -> bool:
    """True when ``scope`` names an evidence term and no item but the test-command one
    has a literal; a ticket with no items is ``missing_done_when``'s problem."""
    items = [item for item in done_when if not _TEST_ITEM_RE.match(item.strip())]
    return bool(done_when) and names_term(scope, terms) and not any(map(has_literal, items))


def ticket_unanchored(ticket: Ticket, terms: Iterable[str]) -> bool:
    """``unanchored`` for a ticket file: the title and the body above ``## Done when``."""
    body = ticket.body
    cut = body.lower().find(_DONE_HEADING)
    scope = f"{ticket.meta.title}\n{body if cut < 0 else body[:cut]}"
    return unanchored(scope, [item.text for item in ticket.done_when], terms)


def criteria_warnings(tickets: Sequence[Ticket], terms: Iterable[str]) -> list[PlanProblem]:
    """An ``unanchored_criteria`` problem for each open unanchored ticket, quoting what
    the planner said it lacked. These never block approval."""
    terms = tuple(terms)
    problems = []
    for ticket in tickets:
        if ticket.meta.status == "done" or not ticket_unanchored(ticket, terms):
            continue
        message = f"{ticket.id}: no 'Done when' item names a concrete value"
        if ticket.meta.needs_examples:
            message += f"; the planner needs: {ticket.meta.needs_examples}"
        problems.append(PlanProblem("unanchored_criteria", (ticket.id,), message))
    return problems

"""``unanchored_criteria``: a ticket whose scope is checkable but whose "Done when" names
no concrete value.

Deliberately simple: a numeric literal or a quoted string anywhere in an item counts as
a value, meaningful or not. It is a prompt for the person reviewing the plan, never a
proof, and it never blocks approval.
"""

import re
from collections.abc import Sequence

from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket

# A number not glued to a word (``19.9``, ``+2.1``, ``200``; not ``T05`` or ``rev1``),
# or a "double", 'single' (not an apostrophe) or “curly” quoted string.
_LITERAL_RE = re.compile(
    r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?!\w)|\"[^\"]+\"|(?<!\w)'[^'\n]+'(?!\w)|“[^”]+”"
)
# Words that say a ticket's behaviour has a determinable result.
_CHECKABLE_RE = re.compile(
    r"\b(?:endpoints?|apis?|routes?|requests?|responses?|returns?|status codes?|http|csv|"
    r"json|data|datasets?|records?|rows?|columns?|pars(?:e|es|ing)|comput(?:e|es|ing)|"
    r"calculat(?:e|es|ing)|totals?|sums?|counts?|averages?|delta|filters?|sort(?:s|ing)?|"
    r"validat(?:e|es|ing|ion)|quer(?:y|ies)|exports?|imports?|convert(?:s|ing)?)\b",
    re.IGNORECASE,
)
_METHOD_RE = re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\b")
# The test-command item every ticket ends with: "`<command>` passes".
_TEST_ITEM_RE = re.compile(r"^`[^`]+` passes$")
_DONE_HEADING = "## done when"


def has_literal(text: str) -> bool:
    return _LITERAL_RE.search(text) is not None


def is_checkable(text: str) -> bool:
    return bool(_CHECKABLE_RE.search(text) or _METHOD_RE.search(text))


def unanchored(scope: str, done_when: Sequence[str]) -> bool:
    """True when ``scope`` reads as checkable and no item but the test-command one has a
    literal; a ticket with no items is ``missing_done_when``'s problem, not this one."""
    items = [item for item in done_when if not _TEST_ITEM_RE.match(item.strip())]
    return bool(done_when) and is_checkable(scope) and not any(map(has_literal, items))


def ticket_unanchored(ticket: Ticket) -> bool:
    """``unanchored`` for a ticket file: the title and the body above ``## Done when``."""
    body = ticket.body
    cut = body.lower().find(_DONE_HEADING)
    scope = f"{ticket.meta.title}\n{body if cut < 0 else body[:cut]}"
    return unanchored(scope, [item.text for item in ticket.done_when])


def criteria_warnings(tickets: Sequence[Ticket]) -> list[PlanProblem]:
    """An ``unanchored_criteria`` problem for each open unanchored ticket, quoting what
    the planner said it lacked. These never block approval."""
    problems = []
    for ticket in tickets:
        if ticket.meta.status == "done" or not ticket_unanchored(ticket):
            continue
        message = f"{ticket.id}: no 'Done when' item names a concrete value"
        if ticket.meta.needs_examples:
            message += f"; the planner needs: {ticket.meta.needs_examples}"
        problems.append(PlanProblem("unanchored_criteria", (ticket.id,), message))
    return problems

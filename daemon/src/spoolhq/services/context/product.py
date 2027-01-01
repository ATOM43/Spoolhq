"""The product around a ticket, for the reviewer's prompt (T120): the plan, the tickets next
to this one, the progress notes, the decisions and the code map.

Everything here is untrusted text. Each part is cut to its cap and escaped for its own tag
block; a part with nothing to show is ``None``, which leaves its block out.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from spoolhq.services.context.budget import NOTE_RESERVE
from spoolhq.services.context.model import (
    DEFAULT_CODE_MAP_CHARS,
    DEFAULT_DECISIONS_LINES,
    DEFAULT_PROGRESS_ENTRIES,
    ContextInputs,
    RepoDocs,
    TicketView,
)
from spoolhq.services.context.render import _clean, fenced
from spoolhq.services.context.slots import context_slots, slot_sources

PLAN_CAP = 10_000
NEIGHBOUR_CAP = 4_000
NEIGHBOURS_CAP = 16_000
TITLE_MAX = 200
# A neighbour's entry has at least this much room for its text, or it is only named.
_MIN_TEXT = 200
_NO_LIMIT = 10_000_000
"""The room for the notes and the map: only each one's own cap cuts it."""


@dataclass(frozen=True)
class PlanTicket:
    id: str
    title: str
    status: str
    body: str = ""
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProductView:
    """The product around one ticket, collected by the caller."""

    tickets: tuple[PlanTicket, ...]
    """The whole plan in its order, the ticket itself included."""
    base_files: frozenset[str]
    """Every file at the commit the change starts from, repo-relative."""
    repo_docs: RepoDocs = RepoDocs()
    """Read with the ticket's changed files left out, so its author can't write to the
    reviewer through them."""
    progress_entries: int = DEFAULT_PROGRESS_ENTRIES
    decisions_lines: int = DEFAULT_DECISIONS_LINES
    code_map: str | None = None
    code_map_chars: int = DEFAULT_CODE_MAP_CHARS
    decisions: Mapping[int, str] = field(default_factory=dict)
    """SpoolHQ's recorded decisions at that commit: each number and its area file."""


Block = dict[str, str | None]
"""A block's ``text`` and its ``note``: what was cut or left out."""


def _title(ticket: PlanTicket, tag: str) -> str:
    title = _clean(" ".join(ticket.title.split()), tag)
    title = title if len(title) <= TITLE_MAX else title[: TITLE_MAX - 1] + "…"
    return f"{ticket.id} · {title} ({ticket.status})"


def _plan(tickets: Sequence[PlanTicket], ticket_id: str) -> Block | None:
    """One line per ticket; over the cap, the tickets nearest to this one in the plan."""
    if not tickets:
        return None
    lines = [
        f"- {_title(t, 'plan')}{' ← this ticket' if t.id == ticket_id else ''}\n" for t in tickets
    ]
    if sum(map(len, lines)) <= PLAN_CAP:
        return {"text": "".join(lines), "note": None}
    own = next((i for i, t in enumerate(tickets) if t.id == ticket_id), len(tickets))
    room, kept = PLAN_CAP - NOTE_RESERVE, set[int]()
    for index in sorted(range(len(lines)), key=lambda i: (abs(i - own), i)):
        if len(lines[index]) > room:
            break
        room -= len(lines[index])
        kept.add(index)
    note = (
        f"[trimmed: kept the {len(kept):,} tickets nearest to this one, "
        f"left out {len(lines) - len(kept):,}]"
    )
    return {"text": "".join(lines[i] for i in sorted(kept)), "note": note}


def _neighbours(tickets: Sequence[PlanTicket], ticket_id: str) -> Block | None:
    """The tickets this one depends on, then those that depend on it, with their full text."""
    by_id = {t.id: t for t in tickets}
    needs = by_id[ticket_id].depends_on if ticket_id in by_id else ()
    found = [(by_id[i], "this ticket depends on it") for i in needs if i in by_id]
    found += [(t, "it depends on this ticket") for t in tickets if ticket_id in t.depends_on]
    room, entries, left_out = NEIGHBOURS_CAP - NOTE_RESERVE, list[str](), 0
    for ticket, relation in found:
        head = f"### {_title(ticket, 'related_tickets')}: {relation}\n\n"
        body = _clean(ticket.body, "related_tickets").strip("\n")
        # What the fence and the blank line around the text take.
        limit = min(NEIGHBOUR_CAP, room) - len(head) - (len(fenced(body)) - len(body)) - 2
        if len(body) > limit and limit < _MIN_TEXT:
            left_out += 1
            continue
        note = ""
        if len(body) > limit:
            kept = limit - NOTE_RESERVE
            note = f"\n[trimmed: kept the first {kept:,} of {len(body):,} characters]"
            body = body[:kept]
        entry = f"{head}{fenced(body)}{note}\n\n"
        entries.append(entry)
        room -= len(entry)
    if not found:
        return None
    more = f"[left out {left_out:,} more related tickets, no room]" if left_out else None
    return {"text": "".join(entries).rstrip("\n"), "note": more}


def product_blocks(product: ProductView, ticket_id: str) -> dict[str, Any]:
    """The ``product`` variable of the reviewer's prompt, by block name. The notes and the
    code map are cut exactly as the implementer's are."""
    inputs = ContextInputs(
        ticket=TicketView(id=ticket_id, title="", body=""),
        spec=None,
        repo_docs=product.repo_docs,
        progress_entries=product.progress_entries,
        decisions_lines=product.decisions_lines,
        code_map=product.code_map,
        code_map_chars=product.code_map_chars,
    )
    blocks: dict[str, Any] = {
        "notes": product.repo_docs.home,
        "plan": _plan(product.tickets, ticket_id),
        "related_tickets": _neighbours(product.tickets, ticket_id),
        "repo_decisions": None,  # only with SpoolHQ's notes in their own folder
    }
    sources = slot_sources(inputs)
    for name, label, trim in context_slots(inputs):
        if name not in ("progress_log", "decisions", "repo_decisions", "code_map"):
            continue
        prefix = f"{label}: "
        notes = [n.removeprefix(prefix) for n in product.repo_docs.notes if n.startswith(prefix)]
        kept = trim(_clean(sources[name] or "", name), _NO_LIMIT, set())
        text = kept.text if kept.text.strip() else ""
        note = "\n".join(_clean(n, name) for n in (kept.note, *notes) if n) or None
        blocks[name] = {"text": text, "note": note} if text or note else None
    return blocks

"""The task's numbered parts, and the plan's ``coverage`` of them.

Code splits the task and checks that every part has exactly one entry that names existing
"Done when" items or a reason. Whether an item really proves its part is the model's claim:
nothing here reads the text for its meaning.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from spoolhq.services.planner.model import NotBuilt, PlanNote, one_line

MAX_PARTS = 200
SHOWN = 80
"""Characters of a part in the prompt's list."""
MAX_TEXT = 500
MAX_NOTE = 300
CONTEXT = "context"
NOT_BUILT = ("person", "out_of_scope")

_ITEM_RE = re.compile(r" *(?:[-*+]|\d{1,9}[.)])(?: +|$)")
_FENCE_RE = re.compile(r" *(`{3,}(?=[^`]*$)|~{3,})")
_HEADING_RE = re.compile(r" {0,3}#{1,6}(?: |$)")
_REF_RE = re.compile(r"(T\d{2,3})\.(\d{1,4})")


@dataclass(frozen=True)
class Part:
    id: str
    text: str
    section: str = field(default="", compare=False)
    """The last heading of the first two levels above it."""


def shorten(text: str, chars: int) -> str:
    text = one_line(text)
    return text if len(text) <= chars else text[: chars - 1] + "…"


def _blocks(task: str) -> list[tuple[tuple[int, str], str]]:
    """Each list item and paragraph with the number of the heading it is under, and the text of
    the last one of the first two levels. An item keeps
    everything indented under it, a nested list too; code blocks of their own are left out."""
    blocks: list[tuple[tuple[int, str], str]] = []
    lines: list[str] = []
    item: int | None = None  # the open item's indentation
    section, top, blank, fence = 0, "", False, ""

    def close() -> None:
        nonlocal item
        text = "\n".join(lines)
        if any(map(str.isalnum, text)):
            blocks.append(((section, top), text))
        lines.clear()
        item = None

    for raw in task.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.expandtabs(4)
        text = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if fence:
            if item is not None:
                lines.append(line)
            if text.startswith(fence) and not text.strip(fence[0]):
                fence = ""
            continue
        if not text:
            blank = True
            if item is None:
                close()
            continue
        inside = item is not None and indent > item
        bare = "".join(text.split())
        if opened := _FENCE_RE.match(line):
            fence = opened[1]
            if inside:
                lines.append(line)
            else:
                close()
        elif inside:
            lines.append(line)
        elif _HEADING_RE.match(line):
            close()
            section += 1
            if not text.startswith("###"):
                top = text.strip("# ")
        elif bare[0] in "-=*_" and bare == bare[0] * len(bare):
            if item is None and lines and bare[0] in "-=":  # it underlines a heading
                lines.clear()
                section += 1
            close()
        elif marker := _ITEM_RE.match(line):
            close()
            item = indent
            lines.append(line[marker.end() :])
        elif lines and not blank:
            lines.append(line)
        else:
            close()
            if indent < 4:  # else an indented code block
                lines.append(line)
        blank = False
    close()
    return blocks


def split_task(task: str) -> tuple[Part, ...]:
    """The task's parts in order, ``S1``, ``S2`` and so on. Above ``MAX_PARTS``, neighbours
    under the same heading are joined."""
    # shortcut: more than 200 headings with one part each stay as they are.
    blocks = _blocks(task)
    while (extra := len(blocks) - MAX_PARTS) > 0:
        joined: list[tuple[tuple[int, str], str]] = []
        for section, text in blocks:
            if extra > 0 and joined and joined[-1][0] == section and "\0" not in joined[-1][1]:
                joined[-1] = (section, f"{joined[-1][1]}\0{text}")  # \0: joined in this pass
                extra -= 1
            else:
                joined.append((section, text))
        if len(joined) == len(blocks):
            break
        blocks = [(section, text.replace("\0", "\n")) for section, text in joined]
    return tuple(Part(f"S{n}", text, top) for n, ((_, top), text) in enumerate(blocks, 1))


def _items_problem(refs: Any, items: Mapping[str, Sequence[str]], test_item: str) -> str | None:
    """Why ``refs`` don't all name an item that counts, or None."""
    if not isinstance(refs, list):
        return "has items that aren't a list"
    for ref in refs:
        found = _REF_RE.fullmatch(ref) if isinstance(ref, str) else None
        if found is None:
            return f"names {shorten(str(ref), SHOWN)}, which isn't a ticket and an item's number"
        ticket, number = found[1], int(found[2])
        if ticket not in items:
            return f"names {ref}, but there is no ticket {ticket}"
        if not 1 <= number <= len(items[ticket]):
            return f"names {ref}, but {ticket} has {len(items[ticket])} items"
        if items[ticket][number - 1] == test_item:
            return f"names {ref}, the test command, which proves no part"
    return None


def _has_first(entry: Mapping[str, Any]) -> bool:
    """Whether the entry, whose items are checked, names the first one of a ticket."""
    return any(int(ref.partition(".")[2]) == 1 for ref in entry.get("items") or ())


def check_coverage(
    raw: Any,
    parts: Sequence[Part],
    items: Mapping[str, Sequence[str]],
    test_item: str,
    *,
    first: str = "",
) -> tuple[list[PlanNote], list[NotBuilt]]:
    """What is wrong with the plan's ``coverage``, and the parts that it says aren't built.
    ``raw`` is the agent's (untrusted), ``items`` the "Done when" texts per ticket, kept ones
    included. The parts under the heading ``first`` need the first item of a ticket."""
    if not parts:
        return [], []
    if not isinstance(raw, list):
        message = f"the plan's coverage of the task's {len(parts)} parts is missing"
        return [PlanNote("uncovered_part", None, message, count=len(parts))], []
    notes: list[PlanNote] = []
    entries: dict[str, list[dict[str, Any]]] = {part.id: [] for part in parts}
    for entry in raw:
        part_id = entry.get("part") if isinstance(entry, dict) else None
        if isinstance(part_id, str) and part_id in entries:
            entries[part_id].append(entry)
        else:
            named = shorten(str(part_id), SHOWN)
            notes.append(
                PlanNote("uncovered_part", None, f"coverage names {named}, which is no part")
            )
    not_built: list[NotBuilt] = []
    for part in parts:
        problem = None
        found = entries[part.id]
        if len(found) != 1:
            problem = f"has {len(found)} entries in coverage" if found else "isn't in coverage"
        elif refs := found[0].get("items"):
            problem = _items_problem(refs, items, test_item)
        elif (why := found[0].get("why")) in NOT_BUILT:
            note = found[0].get("note")
            if isinstance(note, str) and one_line(note):
                text = shorten(part.text, MAX_TEXT)
                not_built.append(NotBuilt(part.id, text, why, shorten(note, MAX_NOTE)))
            else:
                problem = f'is "{why}" without a note'
        elif why != CONTEXT:
            problem = "has no item and no reason"
        if not problem and first and part.section == first and not _has_first(found[0]):
            problem = "says what should happen, so a ticket's first item has to cover it"
        if problem:
            notes.append(
                PlanNote("uncovered_part", None, f"{part.id} {problem}", shorten(part.text, 120))
            )
    return list(dict.fromkeys(notes)), not_built

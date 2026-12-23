"""The ``## Done when`` checklist in a ticket's body (read-only)."""

import re

from spoolhq.services.tickets.model import DoneItem

DONE_WHEN = "done when"

_HEADING_RE = re.compile(r" {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*")
_ITEM_RE = re.compile(r"[ \t]*[-*+][ \t]+\[([ xX])\](?:[ \t]+(.*?))?[ \t]*")
_FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})")
# The marker that says how an item is proved, at the end of its line.
_CHECK_RE = re.compile(r"[ \t]*<!--[ \t]*check:[ \t]*(.*?)[ \t]*-->$")


def split_check(text: str) -> tuple[str, str | None]:
    """``text`` without its trailing ``<!-- check: X -->``, and ``X`` (None if absent)."""
    match = _CHECK_RE.search(text)
    return (text[: match.start()], match[1]) if match else (text, None)


NO_SECTION = "no '## Done when' section"
NO_ITEMS = "the '## Done when' section has no checklist items"


def parse_done_when(body: str) -> tuple[list[DoneItem], list[str]]:
    """The ``- [ ]`` / ``- [x]`` items under the ``## Done when`` heading, and warnings."""
    found, lines = _item_lines(body)
    if not found:
        return [], [NO_SECTION]
    items = []
    for _number, item in lines:
        text, check = split_check(item[2] or "")
        items.append(DoneItem(text=text, checked=item[1] != " ", check=check))
    return items, ([] if items else [NO_ITEMS])


def replace_item(body: str, number: int, text: str) -> str:
    """``body`` with the text of "Done when" item ``number`` (from 1) replaced; its box, its
    check marker and every other line stay. IndexError without that item."""
    line_no, item = _item_lines(body)[1][number - 1]
    lines = body.split("\n")
    old, _check = split_check(item[2] or "")
    start = item.start(2) if item[2] is not None else item.end()
    gap = "" if item[2] is not None else " "
    line = lines[line_no]
    lines[line_no] = line[:start] + gap + text + line[start + len(old) :]
    return "\n".join(lines)


def _item_lines(body: str) -> tuple[bool, list[tuple[int, re.Match[str]]]]:
    """Whether there is a ``## Done when`` section, and its items' line numbers and matches.

    The section runs to the next heading of the same or a higher level. Headings and
    items inside fenced code blocks are ignored. A missing or empty section is a
    warning, not an error.
    """
    items: list[tuple[int, re.Match[str]]] = []
    level: int | None = None  # the Done-when heading's level while inside the section
    found = False
    fence: str | None = None
    for number, raw in enumerate(body.split("\n")):
        line = raw.rstrip("\r")
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match[1]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            continue
        if fence is not None:
            continue
        heading = _HEADING_RE.fullmatch(line)
        if heading:
            depth = len(heading[1])
            if level is not None and depth <= level:
                level = None
            if level is None and not found and heading[2].casefold() == DONE_WHEN:
                level, found = depth, True
            continue
        if level is not None:
            item = _ITEM_RE.fullmatch(line)
            if item:
                items.append((number, item))
    return found, items

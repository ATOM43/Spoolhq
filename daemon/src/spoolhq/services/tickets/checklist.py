"""The ``## Done when`` checklist in a ticket's body (read-only)."""

import re

from spoolhq.services.tickets.model import DoneItem

DONE_WHEN = "done when"

_HEADING_RE = re.compile(r" {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*")
_ITEM_RE = re.compile(r"[ \t]*[-*+][ \t]+\[([ xX])\](?:[ \t]+(.*?))?[ \t]*")
_FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})")
# What starts a block of its own, so doesn't carry an unindented paragraph on: a list item,
# a quote, a fence or a rule.
_BLOCK_RE = re.compile(
    r"[ \t]*(?:(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)|>|`{3}|~{3}|([-*_])(?:[ \t]*\1){2,}[ \t]*$)"
)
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


def whole_items(body: str) -> list[DoneItem]:
    """``parse_done_when``'s items with every line each one spans, not only its first."""
    items = []
    for number, item in _item_lines(body)[1]:
        text, marker, _tail = _whole(body.split("\n"), number, item)
        check = split_check(marker)[1]
        items.append(DoneItem(text=text, checked=item[1] != " ", check=check))
    return items


def replace_item(body: str, number: int, text: str) -> str:
    """``body`` with the whole text of "Done when" item ``number`` (from 1) replaced,
    however many lines it spans; its box, its check marker (now after ``text``) and every
    other line stay. IndexError without that item."""
    line_no, item = _item_lines(body)[1][number - 1]
    lines = body.split("\n")
    _old, marker, tail = _whole(lines, line_no, item)
    start = lines[line_no][: item.start(2)] if item[2] is not None else item[0].rstrip() + " "
    lines[line_no : _last_line(lines, line_no) + 1] = [start + text + marker + tail]
    return "\n".join(lines)


def _whole(lines: list[str], number: int, item: re.Match[str]) -> tuple[str, str, str]:
    """The item starting on line ``number``: its text over all its lines, its check marker
    as written (on the first line or the last) and what ends its last line (a ``\\r``)."""
    rest = [line.rstrip("\r") for line in lines[number + 1 : _last_line(lines, number) + 1]]
    first = item[2] or ""
    text, check = split_check(first)
    marker = first[len(text) :]
    text = "\n".join([text, *rest]).rstrip()
    if check is None:
        marker = text[len(split_check(text)[0]) :]
        text = text[: len(text) - len(marker)].rstrip()
    return text, marker, "\r" if lines[number].endswith("\r") else ""


def _last_line(lines: list[str], first: int) -> int:
    """The last line of the item that starts on line ``first``, as Markdown reads it: lines
    indented under it, and unindented ones that carry its paragraph on. A nested checklist
    item is an item of its own."""
    indent = _indent(lines[first])
    last, paragraph, fence = first, True, None
    for number in range(first + 1, len(lines)):
        line = lines[number].rstrip("\r")
        if fence is not None:
            last = number
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = None
            continue
        if not line.strip():
            paragraph = False
            continue
        if _ITEM_RE.fullmatch(line) or _HEADING_RE.fullmatch(line):
            break
        if _indent(line) > indent:
            opened = re.match(r"\s*(`{3,}|~{3,})", line)
            fence = opened[1] if opened else None
            paragraph = opened is None
        elif not paragraph or _BLOCK_RE.match(line):
            break
        last = number
    return last


def _indent(line: str) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip())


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

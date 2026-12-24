"""Cutting the text into its ``##`` sections, with code fences left alone."""

import re
from dataclasses import dataclass, field

# Linear: the greedy run is followed by something that always matches.
_FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)", re.DOTALL)


@dataclass
class Block:
    """One ``##`` section; ``start`` and ``end`` are indexes into the file's lines."""

    name: str
    start: int
    end: int = 0
    parts: list[tuple[str, int]] = field(default_factory=list)
    """The name and the index of each ``###`` heading in it."""


@dataclass
class Scan:
    blocks: list[Block]
    unclosed: int | None
    """The index of the line that opens a fence nothing closes."""


def heading(line: str, marks: str) -> str | None:
    """The text of a heading of exactly this level, or None."""
    stripped = line.lstrip(" ")
    if len(line) - len(stripped) > 3 or not stripped.startswith(marks):
        return None
    rest = stripped[len(marks) :]
    return rest.strip() if not rest or rest[0] in " \t\r" else None


def scan(lines: list[str]) -> Scan:
    """The sections. A fence that is never closed is read as text, so that the sections
    after it are still checked."""
    blocks, unclosed = _blocks(lines, len(lines))
    if unclosed is not None:
        blocks, _ = _blocks(lines, unclosed)
    return Scan(blocks, unclosed)


def _blocks(lines: list[str], fences_before: int) -> tuple[list[Block], int | None]:
    """The sections, and where a fence is still open at the end. Only lines before
    ``fences_before`` can open a fence."""
    blocks: list[Block] = []
    fence, opened = "", 0
    for index, line in enumerate(lines):
        first = line[:4].lstrip(" ")[:1]
        if first in ("`", "~"):
            match = _FENCE_RE.match(line)
            if match is None:
                continue
            marker, rest = match[1], match[2]
            if fence:
                if marker.startswith(fence) and not rest.strip():
                    fence = ""
            # "```x```" on one line is inline code, not a fence.
            elif index < fences_before and not (marker[0] == "`" and "`" in rest):
                fence, opened = marker, index
        elif first == "#" and not fence:
            name = heading(line, "##")
            if name is not None:
                if blocks:
                    blocks[-1].end = index
                blocks.append(Block(name, index))
            elif blocks and (name := heading(line, "###")) is not None:
                blocks[-1].parts.append((name, index))
    if blocks:
        blocks[-1].end = len(lines)
    return blocks, opened if fence else None

"""The text of a bug's brief: three fixed sections, which this module writes and reads.

What the user types in one of them never adds a section: a heading there becomes a deeper one,
and a code block left open is closed. Reports may come from a repository, so they are untrusted.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from spoolhq.services.tickets.errors import TicketValidationError

TEXT_MAX = 20_000
HAPPENED, EXPECTED, STEPS = SECTIONS = (
    "What happened",
    "What should have happened",
    "How to get there",
)
_SECTION_RE = re.compile(rf"## +({'|'.join(SECTIONS)})(?: +#+)?\s*", re.IGNORECASE)
_HIGH_HEADING_RE = re.compile(r"^( {0,3})(#{1,2})(?=\s|$)")
# As in the planner's ``task_parts``, which splits the same text.
_FENCE_RE = re.compile(r"\s*(`{3,}(?=[^`]*$)|~{3,})")


def _lines(text: str) -> Iterator[tuple[str, bool, str]]:
    """Each line, whether it belongs to a code block, and the fence of the block that is still
    open after it."""
    fence = ""
    for line in text.split("\n"):
        if inside := bool(fence):
            bare = line.strip()
            if bare.startswith(fence) and not bare.strip(fence[0]):
                fence = ""
        elif opened := _FENCE_RE.match(line):
            inside, fence = True, opened[1]
        yield line, inside, fence


def _inside(text: str) -> str:
    """``text`` as it stands in its section: its headings are below the section's."""
    lines, fence = [], ""
    for line, code, fence in _lines(text.strip("\n")):  # noqa: B007 - the last one counts
        lines.append(line if code else _HIGH_HEADING_RE.sub(r"\1##\2", line))
    return "\n".join([*lines, fence] if fence else lines)


@dataclass(frozen=True)
class Report:
    happened: str
    expected: str
    steps: str = ""

    @property
    def text(self) -> str:
        """The brief's text, without a section that has nothing in it."""
        fields = zip(SECTIONS, (self.happened, self.expected, self.steps), strict=True)
        return "\n\n".join(f"## {name}\n\n{_inside(text)}" for name, text in fields if text.strip())


def read_report(text: str) -> Report:
    """The report in ``text``, whose sections may be in any order. TicketValidationError with
    everything that is wrong, in words for whoever wrote it."""
    found: dict[str, list[str]] = {}
    names = {name.casefold(): name for name in SECTIONS}
    errors: list[str] = []
    lines: list[str] = []
    before = lines
    for line, code, _ in _lines(text.replace("\r\n", "\n").replace("\r", "\n")):
        if not code and (heading := _SECTION_RE.fullmatch(line)):
            name, lines = names[heading[1].casefold()], []
            if name in found:
                errors.append(f"The heading “## {name}” is there twice")
            found[name] = lines
        else:
            lines.append(line)
    if "".join(before).strip():
        listed = ", ".join(f"“## {name}”" for name in SECTIONS)
        errors.append(f"Put all text under one of these headings: {listed}")
    happened, expected, steps = (
        _inside("\n".join(found.get(name, []))) if "".join(found.get(name, [])).strip() else ""
        for name in SECTIONS
    )
    if not happened:
        errors.append("Say what happened")
    if not expected:
        errors.append("Say what should have happened")
    if (size := len(happened) + len(expected) + len(steps)) > TEXT_MAX:
        errors.append(f"The report has {size:,} characters, at most {TEXT_MAX:,}")
    if errors:
        raise TicketValidationError(errors)
    return Report(happened, expected, steps)

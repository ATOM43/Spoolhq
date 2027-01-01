"""Putting what one feature adds or changes into the spec that is there.

It works on the sections' exact text: what the answer doesn't hold stays byte for byte, and
its order too. The answer is untrusted; the caller checks the result like any other spec.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace

from spoolhq.services.uispec.model import MAX_SHARED_CHARS, Screen, UiSpec, quote, text_size
from spoolhq.services.uispec.parse import SHARED
from spoolhq.services.uispec.scan import scan
from spoolhq.services.uispec.select import joined, same_text

SHELL, ASSUMPTIONS = "Shell", "Assumptions"
TITLE = "# UI spec\n\n"
_NAMES = {name.casefold(): name for name in SHARED}


@dataclass(frozen=True)
class Merged:
    text: str
    screens: tuple[str, ...]
    """The ids that the answer holds, in its order."""
    shell: bool
    """Whether it holds the shell."""
    assumptions: int
    """How many it adds."""
    dropped: int
    """How many of the oldest assumptions went, to keep the limit."""
    errors: tuple[str, ...]
    """What the format's own checks can't see."""


@dataclass(frozen=True)
class _Part:
    name: str
    """A shared section's name, or a screen's id."""
    screen: bool
    text: str


def _cut(text: str) -> tuple[list[_Part], bool]:
    """The sections of an answer, and whether a code fence in it is never closed."""
    lines = text.split("\n")
    found = scan(lines)
    parts = []
    for block in found.blocks:
        kind, colon, rest = block.name.partition(":")
        screen = bool(colon) and kind.strip().casefold() == "screen"
        name = rest.strip() if screen else _NAMES.get(block.name.casefold(), block.name)
        parts.append(_Part(name, screen, "\n".join(lines[block.start : block.end])))
    return parts, found.unclosed is not None


def section_ids(answer: str) -> tuple[tuple[str, ...], bool]:
    """The ids of the screens in ``answer``, and whether the shell is in it."""
    parts, _ = _cut(answer)
    shell = any(part.name == SHELL and not part.screen for part in parts)
    return tuple(dict.fromkeys(part.name for part in parts if part.screen)), shell


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _instead(old: str, new: str) -> str:
    """``new`` in the place of ``old``, with its line endings and the blank lines after it."""
    return new.replace("\r\n", "\n").rstrip().replace("\n", _eol(old)) + old[len(old.rstrip()) :]


def _status(section: str) -> str | None:
    for line in section.split("\n")[1:]:
        key, colon, value = line.partition(":")
        if not line.strip():
            break
        if colon and key.strip().lower() == "status":
            return value.strip()
    return None


def _without_from(section: str, gone: Collection[str]) -> str:
    """A screen's text without the ``from`` lines that name a screen that is gone."""
    lines = section.split("\n")
    end = next((n for n, line in enumerate(lines) if not line.strip()), len(lines))

    def dead(line: str) -> bool:
        key, _, value = line.partition(":")
        return key.strip().lower() == "from" and value.strip() in gone

    return "\n".join([*(line for line in lines[:end] if not dead(line)), *lines[end:]])


# --- the assumptions --------------------------------------------------------------------


def _items(section: str) -> tuple[str, list[str]]:
    """The heading with the blank lines after it, and the list's items or, without a list, the
    lines, each with its line ending. ``None.`` is no item."""
    lines = section.splitlines(keepends=True)
    start = next((n for n, line in enumerate(lines[1:], 1) if line.strip()), len(lines))
    listed = any(line.startswith(("- ", "* ")) for line in lines[start:])
    items: list[str] = []
    for line in lines[start:]:
        begins = line.startswith(("- ", "* ")) if listed else bool(line.strip())
        if begins or not items:
            items.append(line)
        else:
            items[-1] += line
    if len(items) == 1 and items[0].strip("-*. \r\n").casefold() == "none":
        items = []
    return "".join(lines[:start]), items


def _add_assumptions(old: str, new: str, room: int) -> tuple[str, int, int]:
    """``old`` with the items of ``new`` below its own, how many those are and how many of the
    oldest went, to keep it to ``room`` characters. The new ones always stay."""
    eol = _eol(old)
    head, kept = _items(old)
    added = [item.rstrip().replace("\r\n", "\n").replace("\n", eol) for item in _items(new)[1]]
    if not added:
        return old, 0, 0
    after = old[len(old.rstrip()) :]

    def text(items: list[str]) -> str:
        own = "".join(items).rstrip()
        return head + eol.join([*([own] if own else []), *added]) + after

    dropped = 0
    while dropped < len(kept) and text_size(text(kept[dropped:])) > room:
        dropped += 1
    return text(kept[dropped:]), len(added), dropped


# --- the whole ----------------------------------------------------------------------------


def _errors(
    present: UiSpec,
    parts: list[_Part],
    again: Collection[str],
    shell_again: bool,
    gone: Collection[str],
) -> list[str]:
    known = {screen.id for screen in present.screens}
    names = [(part.name, part.screen) for part in parts]
    errors = []
    for part in parts:
        where = f"screen {quote(part.name)}" if part.screen else part.name
        status = _status(part.text) if part.screen or part.name == SHELL else None
        there = part.name in known if part.screen else present.shell is not None
        allowed = part.name in again if part.screen else shell_again
        if status == "existing" and not allowed:
            errors.append(
                f"{where}: is `existing`, and isn't in <write_again>. Leave out what the brief"
                " doesn't change"
            )
        elif status == "new" and there:
            errors.append(f"{where}: is `new`, but the present spec has it: make it `changed`")
        if part.screen and part.name in gone:
            errors.append(f"{where}: is in <gone> and in the answer, it can't be both")
    for name, screen in dict.fromkeys(names):
        if names.count((name, screen)) > 1:
            where = f"screen {quote(name)}" if screen else name
            errors.append(f"{where}: is in the answer more than once")
    answered = {name for name, screen in names if screen}
    errors += [
        f"screen {quote(i)}: is in <write_again>, so answer with its whole section"
        for i in again
        if i not in answered and i not in gone
    ]
    if shell_again and (SHELL, False) not in names:
        errors.append("Shell: is in <write_again>, so answer with its whole section")
    return errors


def merge_spec(
    present: UiSpec,
    answer: str,
    *,
    again: Collection[str] = (),
    shell_again: bool = False,
    gone: Collection[str] = (),
) -> Merged:
    """``present`` with the sections of ``answer``: one takes the place of the section with its
    name or id, a new screen goes to the end. ``again`` and ``shell_again`` say what has to be
    written again although the feature doesn't change it, and ``gone`` which screens go."""
    parts, unclosed = _cut(answer)
    errors = _errors(present, parts, again, shell_again, gone)
    if unclosed:
        errors.append("a code block in the answer is never closed")
    eol = _eol("".join(section.text for section in present.shared))
    left = {(part.name, part.screen): part for part in parts}
    shared = {section.name: section.text for section in present.shared}
    for name in SHARED:
        part = left.get((name, False))
        if part is None or (name == ASSUMPTIONS and name in shared):
            continue
        shared[name] = _instead(shared.get(name, eol * 2), part.text)
        del left[name, False]
    added = dropped = 0
    if new := left.pop((ASSUMPTIONS, False), None):
        others = sum(text_size(text) for name, text in shared.items() if name != ASSUMPTIONS)
        shared[ASSUMPTIONS], added, dropped = _add_assumptions(
            shared[ASSUMPTIONS], new.text, MAX_SHARED_CHARS - others
        )
    elif ASSUMPTIONS in shared and all(s.name != ASSUMPTIONS for s in present.shared):
        added = len(_items(shared[ASSUMPTIONS])[1])
    screens = []
    for screen in present.screens:
        if (part := left.pop((screen.id, True), None)) is not None:
            screens.append(_instead(screen.text, part.text))
        elif screen.id not in gone:
            dead = not {*gone}.isdisjoint(screen.from_screens)
            screens.append(_without_from(screen.text, gone) if dead else screen.text)
    # What is left is new, or no section of the format, which the parser says.
    fresh = [
        _instead(eol * (2 if n < len(left) else 1), p.text)
        for n, p in enumerate([*left.values()], 1)
    ]
    ids = tuple(dict.fromkeys(part.name for part in parts if part.screen))
    shell = any(part.name == SHELL and not part.screen for part in parts)
    kept = [*shared.values(), *screens]
    if fresh and kept:
        kept[-1] = kept[-1].rstrip("\r\n") + eol * 2
    text = TITLE.replace("\n", eol) + joined([*kept, *fresh])
    return Merged(text, ids, shell, added, dropped, tuple(errors))


# --- what one feature touches ---------------------------------------------------------------


def changed_parts(present: UiSpec, spec: UiSpec) -> tuple[tuple[str, ...], bool]:
    """The screens of ``spec`` that ``present`` has with another text or not at all, and
    whether the shell has another text."""
    before: Mapping[str, str] = {screen.id: screen.text for screen in present.screens}
    ids = tuple(
        s.id for s in spec.screens if s.id not in before or not same_text(before[s.id], s.text)
    )
    shells = [next((s.text for s in x.shared if s.name == SHELL), "") for x in (present, spec)]
    return ids, not same_text(*shells)


def narrowed(spec: UiSpec, screens: Collection[str], shell: bool) -> UiSpec:
    """``spec`` with everything but ``screens`` and, if it is among them, the ``shell`` as
    ``existing``: that is there already, whatever its status says."""

    def there(screen: Screen) -> Screen:
        return screen if screen.id in screens else replace(screen, status="existing")

    frame = spec.shell
    if frame is not None and not shell:
        frame = replace(frame, status="existing")
    return replace(spec, screens=tuple(map(there, spec.screens)), shell=frame)

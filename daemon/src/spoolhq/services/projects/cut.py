"""``project.yaml`` cut into what stays on this machine and what everyone shares, and put
together again: how a plan's settings move (T159).

The text is cut line by line, so comments, key order, quoting and line endings stay. A file
that can't be cut that way (``gates`` in one ``{...}``, say) is written anew by ruamel.yaml,
and one with YAML aliases, which the repository's file may not have, without its comments. The
values are compared each time; a cut that changed one is never used.
"""

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ruamel.yaml.comments import CommentedMap

from spoolhq.services.projects import yaml_io
from spoolhq.services.projects.errors import FILE_NAME, SHARED_FILE, ProjectError
from spoolhq.services.projects.model import LOCAL_KEYS, SHARED_KEYS, GatesSettings, Project
from spoolhq.services.projects.two_files import without

GATES = "gates"
IN_REPOSITORY = {"plan": "repository"}
_ORDER = list(Project.model_fields)
_GATES_ORDER = list(GatesSettings.model_fields)
_LOCAL_GATES = [key.removeprefix(f"{GATES}.") for key in LOCAL_KEYS if key.startswith(f"{GATES}.")]
_LINE = re.compile(r"[^\n]*\n|[^\n]+")
_LOCAL_NAMES = "|".join(key.rpartition(".")[2] for key in LOCAL_KEYS)
_LOCAL_COMMENT = re.compile(rf"\s*#[#\s]*({_LOCAL_NAMES})\s*:")
"""A local setting that is commented out: it may name an endpoint or a path."""


@dataclass
class _Block:
    """One key with its value, and the blank lines and comments above it."""

    key: str
    above: list[str]
    lines: list[str]


def _is_gap(line: str, column: int) -> bool:
    text = line.lstrip(" ")
    return not text.strip() or (text.startswith("#") and len(line) - len(text) <= column)


def _blocks(lines: Sequence[str], doc: Any, start: int, end: int) -> list[_Block]:
    """The keys of ``doc``, which are in ``lines[start:end]``. ValueError when they aren't one
    below the other."""
    if not isinstance(doc, CommentedMap) or doc.fa.flow_style():
        raise ValueError("not a block mapping")
    found: list[_Block] = []
    firsts = [doc.lc.key(key)[0] for key in doc]
    for key, first, following in zip(doc, firsts, [*firsts[1:], None], strict=True):
        last = end if following is None else following
        while following is not None and last > first + 1:
            if not _is_gap(lines[last - 1], doc.lc.key(key)[1]):
                break
            last -= 1
        found.append(_Block(str(key), list(lines[start:first]), list(lines[first:last])))
        start = last
    return found


def _parsed(text: str) -> tuple[list[_Block], Any]:
    doc = yaml_io.parse(text)
    lines = _LINE.findall(text)
    return ([] if doc is None else _blocks(lines, doc, 0, len(lines))), doc


def _merged(one: Sequence[_Block], other: Sequence[_Block], order: list[str]) -> list[_Block]:
    """Both lists as one, by ``order``; within each list the order stays."""
    left, right, found = [*one], [*other], []
    while left and right:
        first = order.index(left[0].key) <= order.index(right[0].key)
        found.append((left if first else right).pop(0))
    return found + left + right


def _drop(blocks: list[_Block], key: str) -> list[_Block]:
    """``blocks`` without ``key``; the comments above it stay."""
    kept: list[_Block] = []
    above: list[str] = []
    for block in blocks:
        if block.key == key:
            above += block.above
            continue
        kept.append(_Block(block.key, above + block.above, block.lines))
        above = []
    if above and kept:
        kept[-1].lines += above
    return kept


def _text(blocks: Sequence[_Block], newline: str) -> str:
    lines = [line for block in blocks for line in (*block.above, *block.lines)]
    ended = [line if line.endswith("\n") else line + newline for line in lines[:-1]]
    return "".join(ended + lines[-1:])


def _share(block: _Block, local: list[_Block]) -> _Block:
    """``block`` as it goes into the repository. The comments above or below it stay on this
    machine if one is a local setting."""
    above, lines, private = block.above, block.lines, []
    end = len(lines)
    while end > 1 and lines[end - 1].lstrip()[:1] in ("", "#"):
        end -= 1
    if _is_private(lines[end:]):
        lines, private = lines[:end], lines[end:]
    if _is_private(above):
        above, private = [], above + private
    if private:
        local.append(_Block(block.key, private, []))
    return _Block(block.key, above, lines)


def _is_private(lines: Sequence[str]) -> bool:
    return any(_LOCAL_COMMENT.match(line) for line in lines)


def _cut_gates(block: _Block, doc: Any, local: list[_Block], shared: list[_Block]) -> None:
    head = doc.lc.key(GATES)[0]
    offset = [""] * head + block.lines  # so the line numbers of ``doc`` fit
    parts = _blocks(offset, doc[GATES], head + 1, len(offset))
    mine: list[_Block] = []
    ours = []
    for part in parts:
        if part.key in _LOCAL_GATES:
            mine.append(part)
        else:
            ours.append(_share(part, mine))
    own = [line for part in mine for line in (*part.above, *part.lines)]
    others = [line for part in ours for line in (*part.above, *part.lines)]
    has_own = any(part.lines for part in mine)
    if ours:
        kept: list[_Block] = []
        shared.append(_share(_Block(GATES, block.above, [block.lines[0], *others]), kept))
        local += kept
    if own:
        above = [] if ours else block.above
        local.append(_Block(GATES, above, [*block.lines[:1], *own] if has_own else own))


def _cut_text(text: str, newline: str) -> tuple[str, str]:
    blocks, doc = _parsed(text)
    local: list[_Block] = []
    shared: list[_Block] = []
    for block in blocks:
        if block.key == GATES and doc[GATES]:
            _cut_gates(block, doc, local, shared)
        elif block.key in LOCAL_KEYS:
            local.append(block)
        else:
            shared.append(_share(block, local))
    plan = _Block("plan", [], [f"plan: repository{newline}"])
    return _text(_merged(_drop(local, "plan"), [plan], _ORDER), newline), _text(shared, newline)


def _join_text(local: str, shared: str, newline: str) -> str:
    ours, shared_doc = _parsed(shared)
    mine, local_doc = _parsed(local)
    mine = _drop(mine, "plan")
    own = next((block for block in mine if block.key == GATES), None)
    gates = next((block for block in ours if block.key == GATES), None)
    if own is not None and gates is not None:
        mine.remove(own)
        parts = [_gate_parts(gates, shared_doc), _gate_parts(own, local_doc)]
        inner = _text(_merged(parts[0], parts[1], _GATES_ORDER), newline)
        gates.above += own.above
        gates.lines = [gates.lines[0], *_LINE.findall(inner)]
    return _text(_merged(mine, ours, _ORDER), newline)


def _gate_parts(block: _Block, doc: Any) -> list[_Block]:
    head = doc.lc.key(GATES)[0]
    offset = [""] * head + block.lines
    return _blocks(offset, doc[GATES], head + 1, len(offset))


def _dumped(text: str, values: Mapping[str, Any], more: str = "") -> Iterator[Callable[[], str]]:
    """``values`` written anew: with the comments of ``text`` and ``more``, then without."""

    def commented() -> str:
        doc = yaml_io.parse(text)
        if not isinstance(doc, CommentedMap):
            doc = CommentedMap()
        for key, node in (yaml_io.parse(more) or {}).items():
            if key == GATES and isinstance(doc.get(key), CommentedMap):
                doc[key].update(node)
            else:
                doc[key] = node
        yaml_io.merge(doc, values)
        return yaml_io.dump(doc) if doc else ""

    yield commented
    yield lambda: yaml_io.dump(yaml_io.to_node(values)) if values else ""


def _values(text: str, name: str, untrusted: bool = False) -> dict[str, Any]:
    data = yaml_io.to_plain(yaml_io.parse(text, name, untrusted=untrusted))
    if not isinstance(data, dict | None):
        raise ProjectError(f"{name}: expected a mapping of settings")
    return data or {}


def _first(
    ways: Iterator[Callable[[], str]], wanted: Mapping[str, Any], newline: str, *, shared: bool
) -> str:
    """The first text that says exactly ``wanted``."""
    name = SHARED_FILE if shared else FILE_NAME
    for way in ways:
        try:
            text = way()
            if _values(text, name, shared) == wanted:
                return text if "\r\n" in text else text.replace("\n", newline)
        except (ProjectError, ValueError, KeyError, TypeError, AttributeError):
            continue
    raise ProjectError(f"{name}: SpoolHQ can't write these settings")


def _checked(text: str) -> str:
    if _is_private(_LINE.findall(text)):
        raise ValueError("a comment has a local setting")
    return text


def cut_settings(text: str) -> tuple[str, str]:
    """The machine's file and the repository's, from one file with every setting."""
    newline = "\r\n" if "\r\n" in text else "\n"
    values = _values(text, FILE_NAME)
    local = {**without(values, SHARED_KEYS), **IN_REPOSITORY}
    shared = without(values, LOCAL_KEYS)

    def cut(index: int) -> Iterator[Callable[[], str]]:
        yield lambda: _cut_text(text, newline)[index]
        yield from _dumped(text, (local, shared)[index])

    def public() -> Iterator[Callable[[], str]]:
        """Without comments, if a local setting would still be in one of them."""
        *commented, plain = cut(1)
        for way in commented:
            yield lambda way=way: _checked(way())  # type: ignore[misc]
        yield plain

    return (
        _first(cut(0), local, newline, shared=False),
        _first(public(), shared, newline, shared=True),
    )


def join_settings(local: str, shared: str) -> str:
    """One file with every setting, for a plan on this machine; the line endings are those of
    ``local``, since git may have changed the others."""
    newline = "\r\n" if "\r\n" in local else "\n"
    shared = shared.replace("\r\n", "\n").replace("\n", newline)
    mine, ours = _values(local, FILE_NAME), _values(shared, SHARED_FILE, untrusted=True)
    values = {key: value for key, value in mine.items() if key != "plan"} | ours
    if GATES in mine and GATES in ours:
        values[GATES] = {**ours[GATES], **mine[GATES]}

    def join() -> Iterator[Callable[[], str]]:
        yield lambda: _join_text(local, shared, newline)
        yield from _dumped(local, values, shared)

    return _first(join(), values, newline, shared=False)

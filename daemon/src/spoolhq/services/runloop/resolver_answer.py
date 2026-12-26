"""The block resolver's answer (T95): read, turned into a proposed change, and checked.

Pure: no git, no files. The answer is untrusted. It is one JSON object, never prose, and it
can only name "Done when" items by number and acceptance cases by name, so no path in it is
ever used. ``propose`` builds the case file it would lead to, refusing whatever goes past a
limit; ``outside_allowlist`` then checks what was actually produced, by path and by section.
"""

import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from spoolhq.services.gates import (
    Case,
    CaseError,
    CaseFile,
    Declined,
    ItemAssertions,
    Resolved,
    command_refusal,
    dump_cases,
    parse_case_file,
    written_by_spoolhq,
)
from spoolhq.services.runloop.resolutions import Change
from spoolhq.services.tickets import DoneItem, parse_done_when, replace_item

_BLOCK_RE = re.compile(r"<resolution>(.*?)</resolution>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"\A```[A-Za-z]*\n(.*)\n```\Z", re.DOTALL)
_HEADING_RE = re.compile(r" {0,3}#{1,2}[ \t]+(.*?)[ \t#]*")


class RefusedResolution(ValueError):
    """The answer can't be used, or proposes something it may not; the message says what."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ItemEdit(_Strict):
    item: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=2_000, pattern=r"^\S([^\r\n]*\S)?$")
    """One line, so it can't open another section of the ticket."""
    assertions: list[str] = Field(min_length=1, max_length=20)


class CaseEdit(_Strict):
    name: str
    case: Case | None = None
    """The case to run instead; ``None`` withdraws it."""


class Answer(_Strict):
    action: Literal["note", "send_back", "item_edit", "case_edit", "decline"]
    reason: str = Field(min_length=1, max_length=2_000, pattern=r"\S")
    note: str | None = Field(default=None, min_length=1, max_length=4_000, pattern=r"\S")
    items: list[ItemEdit] = Field(default=[], max_length=20)
    cases: list[CaseEdit] = Field(default=[], max_length=20)
    verdict: Any = None
    """Never used: only recorded as ignored when the answer has one."""


_CARRIES = {"note": "note", "send_back": "note", "item_edit": "items", "case_edit": "cases"}
"""Each action and the one field that holds its change."""


def parse_answer(final_text: str) -> Answer:
    """The last ``<resolution>`` block, validated: exactly one kind of change."""
    blocks = _BLOCK_RE.findall(final_text)
    if not blocks:
        raise RefusedResolution("no <resolution> block in its final message")
    raw = blocks[-1].strip()
    if fence := _FENCE_RE.match(raw):
        raw = fence[1].strip()
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise RefusedResolution(f"its answer is not valid JSON: {exc}") from None
    if isinstance(data, dict) and (extra := sorted(set(data) - set(Answer.model_fields))):
        raise RefusedResolution(f"it proposes a change outside the allowlist: {', '.join(extra)}")
    try:
        answer = Answer.model_validate_json(raw)
    except ValidationError as exc:
        found = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['msg']}" for e in exc.errors()[:5]
        )
        raise RefusedResolution(f"its answer is invalid: {found}") from None
    given = {field for field in _CARRIES.values() if getattr(answer, field)}
    wanted = {_CARRIES[answer.action]} if answer.action in _CARRIES else set()
    if given != wanted:
        said = ", ".join(sorted(given)) or "nothing"
        raise RefusedResolution(f"action {answer.action!r} must carry only its own change: {said}")
    return answer


def ignored(answer: Answer) -> list[str]:
    """What the answer said that nothing uses."""
    if "verdict" not in answer.model_fields_set:
        return []
    stated = json.dumps(answer.verdict, ensure_ascii=False)[:200]
    return [f"the resolver stated a verdict ({stated}); it has no say in that"]


@dataclass(frozen=True)
class Proposal:
    changes: tuple[Change, ...]
    text: str
    """The ticket's whole case file, as it would be committed."""
    touched: frozenset[int]
    """The items it changes, by their text or their cases."""


def _shown(text: str, assertions: Sequence[str]) -> str:
    return "\n".join([text, *(f"  asserts: {one}" for one in assertions)])


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()


def _edit_item(
    edit: ItemEdit, done_when: Sequence[DoneItem], entry: ItemAssertions | None
) -> tuple[ItemAssertions, Change]:
    """The item's new assertions, at least as many as before. Code can't judge whether the
    words still claim as much: the count is a floor, not a guarantee."""
    if edit.item > len(done_when):
        raise RefusedResolution(f"there is no item {edit.item}")
    old = entry.assertions if entry else []
    if len({_flat(one) for one in edit.assertions}) < len(edit.assertions):
        raise RefusedResolution(f"item {edit.item} repeats an assertion")
    if len(edit.assertions) < len(old):
        raise RefusedResolution(
            f"item {edit.item} would shrink from {len(old)} assertions to {len(edit.assertions)}"
        )
    text = done_when[edit.item - 1].text
    if edit.text == text and edit.assertions == old:
        raise RefusedResolution(f"item {edit.item} would not change")
    change = Change(f"item {edit.item}", _shown(text, old), _shown(edit.text, edit.assertions))
    try:
        # Without its gate_asserts: they counted the old assertions, and no gate decides it now.
        return ItemAssertions(item=edit.item, assertions=edit.assertions), change
    except ValidationError as exc:
        raise RefusedResolution(f"item {edit.item}: {exc.errors()[0]['msg']}") from None


def _case_text(case: Case) -> str:
    return json.dumps(
        case.model_dump(by_alias=True, exclude_none=True, exclude_defaults=True),
        ensure_ascii=False,
    )


def propose(
    answer: Answer,
    ticket_id: str,
    ticket_text: str,
    file: str | None,
    *,
    commands: Sequence[str],
    exact: Sequence[Sequence[str]],
) -> Proposal:
    """The case file ``answer``'s item or case edit leads to. ``ticket_text`` is the ticket
    as judged so far, ``file`` the case file's text, ``commands`` and ``exact`` what a
    command case may run (``command_refusal``). RefusedResolution past any limit."""
    done_when = parse_done_when(ticket_text)[0]
    try:
        before = parse_case_file(file, ticket_id) if file else CaseFile(ticket=ticket_id, cases=[])
    except CaseError as exc:
        raise RefusedResolution(f"the case file is invalid: {exc}") from None
    items = {entry.item: entry for entry in before.items}
    resolved = {entry.item: entry for entry in before.resolved}
    cases, declined = list(before.cases), list(before.declined)
    changes: list[Change] = []
    numbers = [edit.item for edit in answer.items]
    names = [edit.name for edit in answer.cases]
    if len(set(numbers)) < len(numbers) or len(set(names)) < len(names):
        raise RefusedResolution("it changes the same thing twice")
    for edit in answer.items:
        items[edit.item], change = _edit_item(edit, done_when, items.get(edit.item))
        changes.append(change)
        first = resolved.get(edit.item)
        was = done_when[edit.item - 1].text
        if first and first.was and first.text == was:  # its own earlier edit: keep the original
            was = first.was
        resolved[edit.item] = Resolved(item=edit.item, was=was, text=edit.text)
    for change_case in answer.cases:
        at = [i for i, case in enumerate(cases) if case.name == change_case.name]
        if len(at) != 1:
            raise RefusedResolution(f"there is no one case named {change_case.name!r}")
        old, new = cases[at[0]], change_case.case
        if new is None:
            del cases[at[0]]
            if all(c.item != old.item for c in cases) and all(d.item != old.item for d in declined):
                why = f"its case was withdrawn by the resolver: {answer.reason}"[:2_000]
                declined.append(Declined(item=old.item, reason=why))
        elif new.item != old.item or new.name != old.name:
            raise RefusedResolution(f"case {old.name!r} must keep its name and its item")
        elif new == old:
            raise RefusedResolution(f"case {old.name!r} would not change")
        elif new.command and (no := command_refusal(new.command.argv, commands, exact)):
            raise RefusedResolution(f"case {old.name!r}: {no}")
        else:
            cases[at[0]] = new
        after = _case_text(new) if new else None
        changes.append(Change(f'case "{old.name}"', _case_text(old), after))
        resolved.setdefault(old.item, Resolved(item=old.item))
        numbers.append(old.item)
    text = dump_cases(
        ticket_id,
        tuple(cases),
        tuple(sorted(declined, key=lambda d: d.item)),
        tuple(items[n] for n in sorted(items)),
        tuple(resolved[n] for n in sorted(resolved)),
    )
    if file and not written_by_spoolhq(file):
        # Without the hash line: re-approving the plan still knows a person edited this file.
        text = "".join(
            line for line in text.splitlines(True) if not line.startswith("# spoolhq-sha256:")
        )
    try:
        parse_case_file(text, ticket_id)
    except CaseError as exc:
        raise RefusedResolution(f"the changed case file would be invalid: {exc}") from None
    return Proposal(tuple(changes), text, frozenset(numbers))


def apply_resolved(ticket_text: str, resolved: Sequence[Resolved]) -> str:
    """The ticket as it is judged: each resolved item's text in place of the ticket file's,
    unless that was edited since."""
    for entry in resolved:
        items = parse_done_when(ticket_text)[0]
        if entry.text and entry.item <= len(items) and items[entry.item - 1].text == entry.was:
            ticket_text = replace_item(ticket_text, entry.item, entry.text)
    return ticket_text


# --- the allowlist --------------------------------------------------------------------


def _sections(text: str) -> dict[str, list[str]]:
    """The ticket's lines by the ``#`` or ``##`` heading they are under."""
    found: dict[str, list[str]] = {}
    name = "the text before the first heading"
    for line in text.split("\n"):
        if heading := _HEADING_RE.fullmatch(line):
            name = heading[1]
        found.setdefault(name, []).append(line)
    return found


def _ticket_sections(before: str, after: str, touched: Collection[int]) -> list[str]:
    """What differs between two texts of a ticket besides the words of ``touched`` items."""
    old, new = parse_done_when(before)[0], parse_done_when(after)[0]
    if len(old) != len(new):
        return ['the number of "Done when" items']
    bad = [
        f"item {number}"
        + ("" if (a.checked, a.check) == (b.checked, b.check) else "'s box or check marker")
        for number, (a, b) in enumerate(zip(old, new, strict=True), start=1)
        if (a.text != b.text and number not in touched)
        or (a.checked, a.check) != (b.checked, b.check)
    ]
    # With every item's words blanked in both, nothing at all may differ.
    for number in range(1, len(old) + 1):
        before, after = replace_item(before, number, "x"), replace_item(after, number, "x")
    was, now = _sections(before), _sections(after)
    return bad + [
        f"the ticket's {name} section"
        for name in dict.fromkeys([*was, *now])
        if was.get(name) != now.get(name)
    ]


def _file_sections(before: CaseFile, after: CaseFile, touched: Collection[int]) -> list[str]:
    """The case file's entries that differ for an item outside ``touched``."""

    def others(file: CaseFile, section: str) -> list[Any]:
        return [entry for entry in getattr(file, section) if entry.item not in touched]

    return [
        f"the case file's {section} for another item"
        for section in ("items", "cases", "declined", "resolved")
        if others(before, section) != others(after, section)
    ]


def outside_allowlist(
    paths: Collection[str],
    case_file: str,
    ticket: tuple[str, str],
    cases: tuple[CaseFile, CaseFile],
    touched: Collection[int],
) -> list[str]:
    """What a produced change touches that a resolution may not; empty when it may stand.

    By path: ``paths``, every file git says changed, may only be ``case_file``. By section:
    between the ``ticket`` texts and the case files before and after, only the entries and
    the words of the ``touched`` items may differ."""
    bad = [path for path in sorted(paths) if path != case_file]
    return bad + _ticket_sections(*ticket, touched) + _file_sections(*cases, touched)

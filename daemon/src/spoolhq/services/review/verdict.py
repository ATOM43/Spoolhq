"""Reading the reviewer's ``<review>`` block, and computing the verdict from it: pure and
deterministic.

The reviewer reports a result with file evidence per "Done when" item, and the changes it
finds outside the ticket's scope. Nothing here takes a verdict from it: one it states
anyway is ignored and recorded. ``check_review`` drops what the change doesn't support,
then ``compute_verdict`` applies the one rule.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from spoolhq.services.notes import ROOT, NotesHome, is_notes_path
from spoolhq.services.review.model import (
    Evidence,
    ItemResult,
    ItemVerdict,
    ProblemKind,
    ProblemWeight,
    ProductProblem,
    ReviewInputs,
    ScopeFinding,
    Verdict,
)

REASON_MAX = 1000
WHEN_MAX = 300
SHOWN_MAX = 200
"""Untrusted text quoted in a message is cut to this many characters."""
LOCKED = "was written by SpoolHQ's lock step"
PLAN_FILE = "Plan.md"
TICKET_DIRS = ("docs/plan", "tickets")

_BLOCK_RE = re.compile(r"<review>(.*?)</review>", re.DOTALL | re.IGNORECASE)
_COVERAGE_RE = re.compile(r"\bcoverage\b", re.IGNORECASE)
_FENCE_RE = re.compile(r"\A```[A-Za-z]*\n(.*)\n```\Z", re.DOTALL)


class InvalidReview(ValueError):
    """The reviewer's output can't be used; ``errors`` says why, one line each."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


class _Parsed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ParsedEvidence(_Parsed):
    file: str
    location: str = ""


class ParsedItem(_Parsed):
    index: int
    result: ItemResult
    # Optional here: missing evidence downgrades the item, it doesn't ask the model again.
    evidence: tuple[ParsedEvidence, ...] = ()
    reason: str = Field(min_length=1, max_length=REASON_MAX, pattern=r"\S")


class ParsedFinding(_Parsed):
    file: str
    reason: str = Field(min_length=1, max_length=REASON_MAX, pattern=r"\S")


class ParsedProblem(_Parsed):
    kind: ProblemKind
    file: str
    # Optional here: a missing place drops the problem, it doesn't ask the model again.
    location: str = ""
    against: ParsedEvidence
    problem: str = Field(min_length=1, max_length=REASON_MAX, pattern=r"\S")
    fix: str = Field(min_length=1, max_length=REASON_MAX, pattern=r"\S")
    covered_by: str | None = None
    # Both optional, so a project's own older prompt keeps working: without a weight it counts.
    weight: ProblemWeight = "main"
    when: str | None = Field(None, max_length=WHEN_MAX)
    replaces_decision: int | str | None = None
    repeats: int | str | None = None


class ParsedReview(_Parsed):
    items: tuple[ParsedItem, ...]
    scope_findings: tuple[ParsedFinding, ...]
    """Required, so a reviewer that skipped the scope check is not read as "none"."""
    product_problems: tuple[ParsedProblem, ...] = ()
    """Optional, so a project's own prompt from before T120 keeps working."""
    verdict: Any = None
    """Never used: only recorded as ignored when the answer has one."""


def one_line(text: str) -> str:
    """Untrusted ``text`` on one line, cut to ``SHOWN_MAX`` characters."""
    flat = " ".join(text.split())
    return flat if len(flat) <= SHOWN_MAX else flat[: SHOWN_MAX - 1] + "…"


def _location(loc: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in loc) or "review"


def parse_review(final_text: str, n_items: int) -> ParsedReview:
    """The last ``<review>`` block in ``final_text``, validated for ``n_items`` items.

    Raises InvalidReview listing every problem.
    """
    blocks = _BLOCK_RE.findall(final_text)
    if not blocks:
        raise InvalidReview(["no <review> block in the final message"])
    raw = blocks[-1].strip()
    fence = _FENCE_RE.match(raw)
    if fence:
        raw = fence[1].strip()
    try:
        json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InvalidReview([f"the <review> block is not valid JSON: {exc}"]) from None
    try:
        # From the JSON text: strict mode accepts JSON arrays as tuples only there.
        parsed = ParsedReview.model_validate_json(raw)
    except ValidationError as exc:
        raise InvalidReview(
            [f"{_location(err['loc'])}: {err['msg']}" for err in exc.errors()]
        ) from None

    errors: list[str] = []
    seen: set[int] = set()
    for item in parsed.items:
        if not 1 <= item.index <= n_items:
            errors.append(f"items: index {item.index} out of range (1–{n_items})")
        elif item.index in seen:
            errors.append(f"items: index {item.index} appears more than once")
        seen.add(item.index)
    errors += [f"items: index {i} missing" for i in range(1, n_items + 1) if i not in seen]
    if errors:
        raise InvalidReview(errors)
    return parsed


def always_in_scope(path: str, ticket_id: str, home: NotesHome = ROOT) -> bool:
    """Files any ticket may change, so never a scope finding: the plan file, the progress
    and decision notes, and the ticket's own file. The one place this is decided."""
    file = PurePosixPath(path)
    own_file = (
        str(file.parent) in TICKET_DIRS
        and file.suffix == ".md"
        and (file.stem == ticket_id or file.stem.startswith(f"{ticket_id}-"))
    )
    return path == PLAN_FILE or is_notes_path(path, home) or own_file


def _repo_path(file: str, inputs: ReviewInputs) -> str:
    """``file`` as git names it, if the reviewer wrote it absolute, with ``./`` or with
    backslashes; a path that is already in the change is left as it is."""
    file = file.strip()
    if file in inputs.changed_files:
        return file
    file = file.replace("\\", "/").removeprefix(f"{inputs.worktree.as_posix()}/")
    return file.removeprefix("./")


def _evidence_problem(file: str, location: str, item: str, inputs: ReviewInputs) -> str | None:
    shown = one_line(file)
    if not shown:
        return "it named no file"
    if file == inputs.coverage_report:
        if not (_COVERAGE_RE.search(item) and re.search(r"\d", item)):
            return f"{shown} is evidence only for an item that states a coverage figure"
    elif file not in inputs.changed_files:
        return f"{shown} is not in the change"
    elif is_notes_path(file, inputs.notes_home):
        return f"{shown} holds run notes, not the work"
    if not location:
        return f"it gave no line range or symbol in {shown}"
    return None


def _checked_item(said: ParsedItem, text: str, inputs: ReviewInputs) -> ItemVerdict:
    """The item with the evidence the change, or for a coverage figure the coverage report,
    supports; ``not_checked`` without any."""
    kept: list[Evidence] = []
    problems: list[str] = []
    for entry in said.evidence:
        file, location = _repo_path(entry.file, inputs), one_line(entry.location)
        if problem := _evidence_problem(file, location, text, inputs):
            problems.append(problem)
        else:
            kept.append(Evidence(file, location))
    result, downgraded, before = said.result, None, None
    if result != "not_checked" and not kept:
        why = "; ".join(dict.fromkeys(problems)) or "it named no file"
        label = "met" if result == "met" else "not met"
        result, before = "not_checked", said.result
        downgraded = f"the reviewer said {label}, but {why}"
    return ItemVerdict(
        said.index, text, result, said.reason, "reviewer", tuple(kept), downgraded, before
    )


@dataclass(frozen=True)
class CheckedReview:
    items: tuple[ItemVerdict, ...]
    scope_findings: tuple[ScopeFinding, ...]
    ignored: tuple[str, ...]
    product_problems: tuple[ProductProblem, ...] = ()


def _ui_files(inputs: ReviewInputs) -> frozenset[str]:
    """The files of the UI spec the reviewer got; the approved ones can be newer than the
    commit the change starts from."""
    return inputs.ui.files if inputs.ui else frozenset()


def _problem_flaw(
    said: ParsedProblem, here: Evidence, against: Evidence, inputs: ReviewInputs
) -> str | None:
    """Why the problem can't count, or None: both places have to be where they must be."""
    if inputs.product is None:
        return "there is nothing to check it against"
    file, other = one_line(here.file), one_line(against.file)
    if here.file not in inputs.changed_files:
        return f"{file} is not in the change"
    if always_in_scope(here.file, inputs.ticket_id, inputs.notes_home):
        return f"{file} is always in scope"
    if here.file in inputs.spoolhq_files:
        return f"{file} {LOCKED}"
    if not here.location:
        return f"it gave no line range or symbol in {file}"
    if against.file not in inputs.product.base_files | _ui_files(inputs):
        return f"{other or 'the file it clashes with'} did not exist before the change"
    if said.kind != "contradicts" and is_notes_path(against.file, inputs.notes_home):
        return f"{other} holds notes, not the product"
    if not against.location:
        return f"it gave no line range or symbol in {other}"
    if here == against:
        return "it names the same place twice"
    return None


def _handed_to(
    said: ParsedProblem, weight: ProblemWeight, inputs: ReviewInputs
) -> tuple[str | None, str | None]:
    """The open ticket the problem can be left for, or None and why it can't."""
    if said.covered_by is None or inputs.product is None:
        return None, None
    ticket = said.covered_by.strip()
    status = {t.id: t.status for t in inputs.product.tickets}.get(ticket)
    if said.kind == "breaks" and weight == "main":
        why = "a change that breaks something is never left for later"
    elif ticket == inputs.ticket_id:
        why = "it is this ticket"
    elif status is None:
        why = "there is no such ticket"
    elif status == "done":
        why = "that ticket is done"
    else:
        return ticket, None
    return None, f"covered_by {one_line(ticket) or '(empty)'} ignored: {why}"


def _replaced(
    said: ParsedProblem, against: Evidence, inputs: ReviewInputs
) -> tuple[int | None, str | None]:
    """The decision the ticket replaces, or None and why the reviewer's number doesn't count:
    it must be a recorded one, and the problem must be against the file that holds it."""
    if said.replaces_decision is None or inputs.product is None:
        return None, None
    given, home = str(said.replaces_decision).strip(), inputs.notes_home
    number = int(given) if re.fullmatch(r"[0-9]{1,6}", given) else 0
    area = inputs.product.decisions.get(number)
    if said.kind != "contradicts":
        why = "only a change that goes against a decision can replace one"
    elif not is_notes_path(against.file, home):
        why = f"{one_line(against.file)} isn't one of SpoolHQ's notes files"
    elif area is None:
        why = "there is no such decision"
    elif against.file not in (area, home.decisions):
        why = f"that decision is in {area}"
    else:
        return number, None
    return None, f"replaces_decision {one_line(given) or '(empty)'} ignored: {why}"


def _repeated(said: ParsedProblem, inputs: ReviewInputs) -> tuple[int | None, str | None]:
    """The entry of ``asked_before`` the problem repeats, or None and why the number doesn't
    count."""
    if said.repeats is None:
        return None, None
    given = str(said.repeats).strip()
    number = int(given) if re.fullmatch(r"[0-9]{1,6}", given) else 0
    if 1 <= number <= len(inputs.asked_before):
        return number, None
    why = "no earlier review of this ticket asked for anything with that number"
    return None, f"repeats {one_line(given) or '(empty)'} ignored: {why}"


def _checked_problems(
    inputs: ReviewInputs, parsed: ParsedReview
) -> tuple[list[ProductProblem], list[str]]:
    """The product problems whose two places hold, and what was dropped or ignored."""
    kept: list[ProductProblem] = []
    ignored: list[str] = []
    for said in parsed.product_problems:
        here = Evidence(_repo_path(said.file, inputs), one_line(said.location))
        against = Evidence(_repo_path(said.against.file, inputs), one_line(said.against.location))
        if flaw := _problem_flaw(said, here, against, inputs):
            ignored.append(f"product problem ({said.kind}) dropped: {flaw}")
            continue
        weight, named = said.weight, f"product problem ({said.kind}) in {one_line(here.file)}"
        decision = said.kind == "contradicts" and against.file not in _ui_files(inputs)
        if decision and weight == "edge":
            weight = "main"
            ignored.append(f"{named}: weight edge ignored: going against a decision always counts")
        replaces, unknown = _replaced(said, against, inputs)
        ticket, why = _handed_to(said, weight, inputs) if replaces is None else (None, None)
        repeats, unasked = _repeated(said, inputs)
        ignored += [f"{named}: {reason}" for reason in (unknown, why, unasked) if reason]
        kept.append(
            ProductProblem(
                kind=said.kind,
                file=here.file,
                location=here.location,
                against=against,
                problem=said.problem.strip(),
                fix=said.fix.strip(),
                covered_by=ticket,
                weight=weight,
                when=" ".join((said.when or "").split()) or None,
                replaces_decision=replaces,
                repeats=repeats,
            )
        )
    return kept, ignored


def check_review(inputs: ReviewInputs, parsed: ParsedReview) -> CheckedReview:
    """What ``parsed`` says that the change supports. Gate-checked items take the gates'
    answer; a partly covered one is the reviewer's, its reason naming what the gate said. A
    result without usable file evidence becomes ``not_checked``, a finding must name a
    changed file that isn't always in scope, SpoolHQ's own lockfile or one an earlier review
    asked to fix; whatever is dropped is recorded."""
    by_index = {item.index: item for item in parsed.items}
    items: list[ItemVerdict] = []
    for index, text in enumerate(inputs.done_when, start=1):
        check = inputs.gate_checked.get(index)
        if check and not check.partial:
            result: ItemResult = "met" if check.passed else "not_met"
            reason = f"checked by the gates: {one_line(check.describe())}"
            items.append(ItemVerdict(index, text, result, reason, "gates"))
        else:
            item = _checked_item(by_index[index], text, inputs)
            if check:
                gate = f"partly checked by the gates: {one_line(check.describe())}"
                item = replace(item, reason=f"{item.reason}\n\n({gate})")
            items.append(item)

    ignored: list[str] = []
    if "verdict" in parsed.model_fields_set:
        stated = one_line(json.dumps(parsed.verdict, ensure_ascii=False))
        ignored.append(f"the reviewer stated a verdict ({stated}); code computes it")
    asked: dict[str, str] = {}
    for note in inputs.asked_before:  # newest first
        for path in (note.file, note.against_file):
            asked.setdefault(path, note.attempt)
    findings: list[ScopeFinding] = []
    for said in parsed.scope_findings:
        file = _repo_path(said.file, inputs)
        if file not in inputs.changed_files:
            ignored.append(f"scope finding dropped: {one_line(file)} is not in the change")
        elif always_in_scope(file, inputs.ticket_id, inputs.notes_home):
            ignored.append(f"scope finding dropped: {one_line(file)} is always in scope")
        elif file in inputs.spoolhq_files:
            ignored.append(f"scope finding dropped: {one_line(file)} {LOCKED}")
        elif file in asked:
            ignored.append(
                f"scope finding dropped: {one_line(file)} had to change for the fix that the "
                f"review of attempt {asked[file]} asked for"
            )
        else:
            findings.append(ScopeFinding(file, " ".join(said.reason.split())))
    problems, dropped = _checked_problems(inputs, parsed)
    return CheckedReview(
        tuple(items), tuple(findings), (*ignored, *dropped), product_problems=tuple(problems)
    )


def _numbered(items: Sequence[ItemVerdict], one: str, many: str) -> str:
    numbers = ", ".join(str(item.index) for item in items)
    return f"item {numbers} {one}" if len(items) == 1 else f"items {numbers} {many}"


def compute_verdict(
    items: Sequence[ItemVerdict],
    findings: Sequence[ScopeFinding],
    problems: Sequence[ProductProblem] = (),
) -> tuple[Verdict, str]:
    """The verdict and the rule that gave it: ``approved`` only when there are items, every
    one is ``met``, no change is outside the scope and no product problem is sent back."""
    if not items:
        return "changes_requested", 'there is no "Done when" item to check'
    why = []
    if unmet := [item for item in items if item.result == "not_met"]:
        why.append(_numbered(unmet, "is not met", "are not met"))
    # Anything that is neither met nor not met counts as not checked, never as a pass.
    if unchecked := [item for item in items if item.result not in ("met", "not_met")]:
        why.append(_numbered(unchecked, "could not be checked", "could not be checked"))
    if files := list(dict.fromkeys(finding.file for finding in findings)):
        why.append(f"outside the ticket's scope: {', '.join(files)}")
    if clashes := [f"{p.kind} in {p.file}" for p in problems if p.sent_back]:
        why.append(f"problems with the rest of the product: {', '.join(dict.fromkeys(clashes))}")
    if why:
        return "changes_requested", "; ".join(why)
    return "approved", "every item is met and no change is outside the ticket's scope"


def plan_problem(items: Sequence[ItemVerdict]) -> str | None:
    """What to tell a person about ``not_checked`` items: what could not be verified and
    the ways forward, with no claim about whose fault it is. None when every item was
    checked."""
    unchecked = [item for item in items if item.result == "not_checked"]
    if not unchecked:
        return None
    named = "; ".join(
        f'item {item.index} "{one_line(item.item)}" ({one_line(item.downgraded or item.reason)})'
        for item in unchecked
    )
    return (
        f'the review could not verify "Done when" {named}. Ways forward: reword the item so '
        "the change can show it, add an acceptance case that checks it, or unblock the "
        "ticket with a note"
    )

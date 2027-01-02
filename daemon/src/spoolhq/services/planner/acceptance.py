"""The authoring pass: the planner's backend turns one ticket's "Done when" items into
acceptance cases (``services/gates/cases.py``) before the ticket first runs.

The agent reads the repository and answers with one ``<cases>`` block of YAML: each item's
assertions, the cases with the assertions each proves (T100), the assertions another
gate's passing proves (``gate_asserts``, only for gates the project declares), and under
``declined`` each item the two case kinds can't check, with why. Code checks
the answer: valid cases that no rule in ``case_rules`` refuses. A case that runs a command
the interface declares only with a placeholder declines its item with why. An item
neither covered nor declined is declined for it. Declining is a valid answer, not a
failure: the ticket runs, and its acceptance gate reports those items ``not_checked``.
An invalid answer is retried once with the errors; in the second, a case the rules refuse
is left out instead of failing the answer. Everything the agent wrote is
untrusted and parsed with the safe loader.
"""

import json
import re
import shlex
import threading
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml.error import YAMLError

from spoolhq.services.agents import AgentEvent, AgentPolicy, AgentRunner, Budget, Outcome, RunResult
from spoolhq.services.context import escape_closing_tag, keep_head, render_template
from spoolhq.services.gates import (
    ACCEPTANCE,
    Case,
    CaseError,
    Declined,
    ItemAssertions,
    load_yaml,
    parse_case_file,
)
from spoolhq.services.planner.case_rules import case_refusal, case_refusals
from spoolhq.services.planner.checks import GATE, declared_gates
from spoolhq.services.planner.criteria import interface_commands, is_test_item
from spoolhq.services.planner.evidence import (
    Source,
    collect_evidence,
    sample_identifiers,
    trim_evidence,
)
from spoolhq.services.projects import Project
from spoolhq.services.tickets import DoneItem, Ticket

ACCEPTANCE_TEMPLATE = "acceptance.md.j2"
MAX_TURNS = 20
ATTEMPTS = 2
_BLOCK_RE = re.compile(r"<cases>(.*?)</cases>", re.DOTALL)
_FENCE_RE = re.compile(r"^```[a-zA-Z]*\n(.*)\n```$", re.DOTALL)
UNCOVERED = "the authoring pass wrote no case for it"
MARKED = "{text} (marked as checked by the `{gate}` gate)"
MAX_REASON = 2_000
"""``Declined.reason``'s limit; a refused command's text can be longer."""


@dataclass(frozen=True)
class Authored:
    """What the pass produced: cases, the items it declined and the items' assertions,
    or ``error`` (an agent or answer failure, so nothing to commit), and the tokens it used."""

    cases: tuple[Case, ...] = ()
    declined: tuple[Declined, ...] = ()
    items: tuple[ItemAssertions, ...] = ()
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cost_micro_usd: int | None = None
    errored: bool = False
    """``error`` is one of the agent's own (``RunResult.errored``)."""


def _ignore(_event: AgentEvent) -> None:
    pass


def other_gates(settings: Project) -> dict[str, str | None]:
    """The project's gates besides acceptance, each with its command; None: built in."""
    commands = settings.commands.model_dump()
    commands["format"] = commands.get("format_check") or commands.get("format")
    return {name: commands.get(name) for name in declared_gates(settings) if name != ACCEPTANCE}


def _prompt_item(item: DoneItem) -> str:
    """The item's text, and the gate its ``check`` names, which the text doesn't show."""
    gate = (item.check or "").removeprefix(GATE)
    if gate in ("", item.check, ACCEPTANCE) or is_test_item(item.text):
        return item.text
    return MARKED.format(text=item.text, gate=gate)


def render_acceptance_prompt(
    ticket: Ticket,
    spec: str | None,
    evidence: Sequence[Source],
    *,
    commands: Sequence[str],
    has_start: bool,
    max_chars: int,
    evidence_chars: int,
    gates: Mapping[str, str | None] | None = None,
    previous_errors: Sequence[str] = (),
    override_dir: Path | None = None,
    feature: str | None = None,
) -> str:
    """The pass's prompt; the brief of the ticket's ``feature`` and then the spec get at most
    half of ``max_chars`` together."""
    items = [item.text for item in ticket.done_when]
    test_item = next((i for i, item in enumerate(items, 1) if is_test_item(item)), None)
    room = max_chars // 2
    brief = keep_head(escape_closing_tag(feature, "feature"), room) if feature else None
    room -= len(brief.text) if brief else 0
    trimmed = keep_head(escape_closing_tag(spec, "spec"), room) if spec else None
    text, note = trim_evidence(list(evidence), evidence_chars) if evidence_chars else ("", None)
    declared = interface_commands(ticket)

    def esc(value: str) -> str:
        return escape_closing_tag(value, "ticket")

    variables: dict[str, Any] = {
        "ticket": {
            "id": ticket.id,
            "title": esc(ticket.meta.title),
            "body": esc(ticket.text),
            "done_when": [esc(_prompt_item(item)) for item in ticket.done_when],
        },
        "gates": gates or {},
        "test_item": test_item,
        "spec": {"text": trimmed.text, "note": trimmed.note} if trimmed else None,
        "feature": {"text": brief.text, "note": brief.note} if brief else None,
        "evidence": (
            {"text": escape_closing_tag(text, "evidence"), "note": note} if text else None
        ),
        "commands": list(commands),
        "declared": [shlex.join(argv) for argv in declared.exact],
        "unusable": [why for _command, why in declared.unusable],
        "has_start": has_start,
        "previous_errors": list(previous_errors) or None,
    }
    rendered, _ = render_template(ACCEPTANCE_TEMPLATE, variables, override_dir=override_dir)
    return rendered


def check_answer(
    final_text: str,
    ticket: Ticket,
    *,
    commands: Sequence[str],
    has_start: bool,
    gates: Collection[str] = (),
    drop_refused: bool = False,
) -> tuple[tuple[Case, ...], tuple[Declined, ...], tuple[ItemAssertions, ...]]:
    """The answer's cases and declined items, every item but the test one in either, and
    the items' assertions, which every item with a case must have. ``gates`` are the
    ones ``gate_asserts`` may name. With ``drop_refused`` a case the rules refuse
    (``case_rules``) is left out, and its item declined with why unless another case or a
    ``gate_asserts`` is left for it.
    Raises CaseError, naming every problem, when the answer itself is invalid."""
    blocks = _BLOCK_RE.findall(final_text)
    if not blocks:
        raise CaseError("no <cases> block in the final message")
    text = blocks[-1].strip()
    if fence := _FENCE_RE.match(text):
        text = fence[1]
    items = [item.text for item in ticket.done_when]
    try:
        data = load_yaml(text)
    except YAMLError as exc:
        raise CaseError(f"the <cases> block is not valid YAML: {exc}") from None
    if not isinstance(data, dict) or not data or not set(data) <= {"items", "cases", "declined"}:
        raise CaseError("the <cases> block may hold only 'items', 'cases' and 'declined'")
    # Back through parse_case_file as one line of JSON (which is YAML) to validate it.
    body = {
        "ticket": ticket.id,
        "items": data.get("items") or [],
        "cases": data.get("cases") or [],
        "declined": data.get("declined") or [],
    }
    try:
        # Unescaped: YAML reads JSON's surrogate pair for an emoji as two broken characters.
        parsed = parse_case_file(json.dumps(body, ensure_ascii=False) + "\n", ticket.id)
    except UnicodeEncodeError:
        why = "the <cases> block holds half a surrogate pair; write the character itself"
        raise CaseError(why) from None
    problems: list[str] = []

    def not_an_item(number: int) -> bool:
        return number > len(items) or is_test_item(items[number - 1])

    placeholders = {why for _command, why in interface_commands(ticket).unusable}
    # A case refused for what the interface leaves open declines its item, with why.
    dropped: dict[int, str] = {}
    refused: dict[int, str] = {}
    problems += [
        f"items: item {entry.item} is not an item to cover"
        for entry in parsed.items
        if not_an_item(entry.item)
    ]
    problems += [
        f"items: item {entry.item}'s gate_asserts names {gate!r}, which is not one of"
        f" this project's gates: {', '.join(gates) or '(none)'}"
        for entry in parsed.items
        for gate in entry.gate_asserts
        if gate not in gates
    ]
    decomposed = {entry.item for entry in parsed.items}
    kept: list[Case] = []
    for case in parsed.cases:
        if not_an_item(case.item):
            problems.append(f"{case.name}: item {case.item} is not an item to cover")
        elif case.item not in decomposed:
            problems.append(f"{case.name}: item {case.item} has no assertions under 'items'")
        first = case_refusal(case, ticket, commands=commands, has_start=has_start)
        if first is not None and first.reason in placeholders:
            dropped.setdefault(case.item, first.reason)
            continue
        if first is not None and drop_refused:
            refused.setdefault(case.item, first.reason)
            continue
        problems += [
            f"{case.name}: {refusal.reason}"
            for refusal in case_refusals(case, ticket, commands=commands, has_start=has_start)
        ]
        kept.append(case)
    covered = {case.item for case in parsed.cases}
    for item in parsed.declined:
        if not_an_item(item.item) or item.item in covered:
            problems.append(f"declined item {item.item} is not an uncovered item to cover")
    if problems:
        raise CaseError("; ".join(problems))
    declined = list(parsed.declined)
    covered = {case.item for case in kept}
    # An item in both `gate_asserts` and `declined` is kept as written: declined wins.
    by_gate = {entry.item for entry in parsed.items if entry.gate_asserts}
    unproved = {number: why for number, why in refused.items() if number not in by_gate}
    declined += [
        Declined(item=number, reason=why[:MAX_REASON])
        for number, why in {**unproved, **dropped}.items()
        if number not in covered
    ]
    said = covered | by_gate | {item.item for item in declined}
    declined += [
        Declined(item=number, reason=UNCOVERED)
        for number, item in enumerate(items, 1)
        if number not in said and not is_test_item(item)
    ]
    declined.sort(key=lambda item: item.item)
    return tuple(kept), tuple(declined), tuple(parsed.items)


def author_cases(
    settings: Project,
    ticket: Ticket,
    runner: AgentRunner,
    *,
    spec: str | None,
    home: Path,
    cancel: threading.Event,
    override_dir: Path | None = None,
    feature: str | None = None,
) -> Authored:
    """Run the pass for ``ticket``: read-only, in the project's repository, with the spec, the
    brief of its ``feature`` and T69's evidence inventory."""
    named = "\n\n".join(text for text in (feature, spec) if text) or None
    found = sample_identifiers(settings, named)
    evidence = [*([found] if found else []), *collect_evidence(settings, named)]
    # The ticket's declared commands are allowed too, exactly (``check_answer``).
    commands = list(settings.commands.for_implementer().values())
    has_start = bool(settings.gates.acceptance.start or settings.commands.start)
    gates = other_gates(settings)
    policy = AgentPolicy.read_only_for(settings.repo_path, home, role="planner")
    results: list[RunResult] = []
    errors: list[str] = []

    def done(**fields: Any) -> Authored:
        costs = [r.cost_micro_usd for r in results if r.cost_micro_usd is not None]
        return Authored(
            input_tokens=sum(r.input_tokens for r in results),
            cache_read_tokens=sum(r.cache_read_tokens for r in results),
            output_tokens=sum(r.output_tokens for r in results),
            cost_micro_usd=sum(costs) if costs else None,
            **fields,
        )

    final: list[str] = []

    def capture(message: dict[str, Any]) -> None:
        if message.get("type") == "result" and isinstance(message.get("result"), str):
            final.append(message["result"])

    for _attempt in range(ATTEMPTS):
        final.clear()
        prompt = render_acceptance_prompt(
            ticket,
            spec,
            evidence,
            commands=commands,
            has_start=has_start,
            max_chars=settings.context.max_chars,
            evidence_chars=settings.context.evidence_chars,
            gates=gates,
            previous_errors=errors,
            override_dir=override_dir,
            feature=feature,
        )
        result = runner.run(
            prompt,
            policy,
            Budget(max_turns=MAX_TURNS, max_usd=None, max_tokens=None),
            on_event=_ignore,
            on_raw=capture,
            cancel=cancel,
        )
        results.append(result)
        if result.outcome is not Outcome.COMPLETED:
            detail = f": {result.error}" if result.error else ""
            error = f"the authoring pass ended: {result.outcome.value}{detail}"
            return done(error=error, errored=result.errored)
        try:
            cases, declined, items = check_answer(
                final[-1] if final else result.summary,
                ticket,
                commands=commands,
                has_start=has_start,
                gates=gates,
                drop_refused=bool(errors),  # no try is left: one bad case can't hold the ticket
            )
        except CaseError as exc:
            errors = [str(exc)]
            continue
        return done(cases=cases, declined=declined, items=items)
    return done(error="the authoring pass's answer was invalid: " + "; ".join(errors))

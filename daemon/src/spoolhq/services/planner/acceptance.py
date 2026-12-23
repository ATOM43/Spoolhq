"""The authoring pass: the planner's backend turns one ticket's "Done when" items into
acceptance cases (``services/gates/cases.py``) before the ticket first runs.

The agent reads the repository and answers with one ``<cases>`` block of YAML: each item's
assertions, the cases with the assertions each proves (T100), the assertions another
gate's passing proves (``gate_asserts``, only for gates the project declares), and under
``declined`` each item the two case kinds can't check, with why. Code checks
the answer: valid cases, ``http`` cases only when there is a ``start`` command, and
command cases only from the implementer's own commands or exactly as the ticket's
``## Interface`` declares one, no literal integer id the ticket doesn't fix, and no
``json`` list longer than three items the ticket doesn't give the length of. A case that
reads ``{{stepN.id}}`` from a declared list route is refused too, pointing at ``select``
(decision 669). A case that runs a command the interface declares only with a
placeholder declines its item with why. An item
neither covered nor declined is declined for it. Declining is a valid answer, not a
failure: the ticket runs, and its acceptance gate reports those items ``not_checked``.
An invalid answer is retried once with the errors. Everything the agent wrote is
untrusted and parsed with the safe loader.
"""

import json
import re
import shlex
import threading
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from ruamel.yaml.error import YAMLError

from spoolhq.services.agents import AgentEvent, AgentPolicy, AgentRunner, Budget, Outcome, RunResult
from spoolhq.services.context import escape_closing_tag, keep_head, render_template
from spoolhq.services.gates import (
    ACCEPTANCE,
    STEP_REF,
    Case,
    CaseError,
    Declined,
    HttpCase,
    ItemAssertions,
    command_refusal,
    load_yaml,
    parse_case_file,
)
from spoolhq.services.planner.checks import GATE, declared_gates
from spoolhq.services.planner.criteria import (
    fixed_ids,
    interface_commands,
    is_test_item,
    list_routes,
    literal_numbers,
    returns_list,
)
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
MAX_LIST = 3
"""The longest expected ``json`` list a case may hold unless the ticket states its length."""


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
    cost_micro_usd: int | None = None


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
) -> str:
    """The pass's prompt; the spec gets at most half of ``max_chars``."""
    items = [item.text for item in ticket.done_when]
    test_item = next((i for i, item in enumerate(items, 1) if is_test_item(item)), None)
    trimmed = keep_head(escape_closing_tag(spec, "spec"), max_chars // 2) if spec else None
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
) -> tuple[tuple[Case, ...], tuple[Declined, ...], tuple[ItemAssertions, ...]]:
    """The answer's cases and declined items, every item but the test one in either, and
    the items' assertions, which every item with a case must have. ``gates`` are the
    ones ``gate_asserts`` may name.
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
    parsed = parse_case_file(json.dumps(body) + "\n", ticket.id)
    problems: list[str] = []

    def not_an_item(number: int) -> bool:
        return number > len(items) or is_test_item(items[number - 1])

    declared = interface_commands(ticket)
    routes = list_routes(ticket)
    ticket_text = f"{ticket.meta.title}\n{ticket.text}"
    fixed, stated = fixed_ids(ticket_text), literal_numbers(ticket_text)
    # A case refused for what the interface leaves open declines its item, with why.
    dropped: dict[int, str] = {}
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
        if case.http is not None and not has_start:
            problems.append(f"{case.name}: no start command, so no http case can run")
        if case.command is not None and (
            refused := command_refusal(case.command.argv, commands, declared.exact)
        ):
            argv0 = case.command.argv[0]
            why = next((w for c, w in declared.unusable if c.split()[0] == argv0), None)
            if why is None:
                problems.append(f"{case.name}: {refused}")
            dropped.setdefault(case.item, why or refused)
            continue
        if case.http is not None:
            if why := _id_from_list(case.http, routes):
                problems.append(f"{case.name}: {why}")
            problems += _unfixed(case, fixed, stated)
        kept.append(case)
    covered = {case.item for case in parsed.cases}
    for item in parsed.declined:
        if not_an_item(item.item) or item.item in covered:
            problems.append(f"declined item {item.item} is not an uncovered item to cover")
    if problems:
        raise CaseError("; ".join(problems))
    declined = list(parsed.declined)
    covered = {case.item for case in kept}
    declined += [
        Declined(item=number, reason=why)
        for number, why in dropped.items()
        if number not in covered
    ]
    # An item in both `gate_asserts` and `declined` is kept as written: declined wins.
    by_gate = {entry.item for entry in parsed.items if entry.gate_asserts}
    said = covered | by_gate | {item.item for item in declined}
    declined += [
        Declined(item=number, reason=UNCOVERED)
        for number, item in enumerate(items, 1)
        if number not in said and not is_test_item(item)
    ]
    declined.sort(key=lambda item: item.item)
    return tuple(kept), tuple(declined), tuple(parsed.items)


def _id_from_list(http: HttpCase, routes: Sequence[tuple[str, str]]) -> str | None:
    """Why the case reads ``{{stepN.id}}`` from a step whose declared route returns a
    list, which has no ``id`` field, or ``None``: ``select`` is the way to read one."""
    steps = [*http.before, http]
    used = " ".join(json.dumps([step.path, step.body]) for step in steps)
    for ref in STEP_REF.finditer(used + json.dumps(http.json_subset)):
        step = steps[int(ref[1]) - 1]
        if returns_list(routes, step.method, step.path):
            return (
                f"{ref[0]} reads the id of {step.method} {step.path}, which the interface"
                " declares returns a list; give that step a `select` block that picks the"
                " one element by a field the fixture data makes unique, and use"
                " {{<as>}}, or decline the item"
            )
    return None


def _unfixed(case: Case, fixed: set[str], stated: set[str]) -> list[str]:
    """A literal id the ticket doesn't fix (in a path or after ``id``), and an expected
    ``json`` list longer than three items whose length the ticket doesn't state: the
    evidence shows only an excerpt of a list, so a whole one can't come from it."""
    problems = [
        f"{case.name}: the id {value} in its {where} is not fixed by the ticket;"
        " take it from an earlier step with {{stepN.id}} or a `select`, or decline the item"
        for where, value in _literal_ids(case)
        if value not in fixed
    ]
    problems += [
        f"{case.name}: its json expects a list of {size} items and the ticket doesn't"
        f" state {size}; evidence lists are excerpts, so expect at most {MAX_LIST} items"
        for size in _list_sizes(case.http.json_subset if case.http else None)
        if size > MAX_LIST and str(size) not in stated
    ]
    return problems


def _list_sizes(value: Any) -> Iterator[int]:
    if isinstance(value, dict):
        value = list(value.values())
    elif isinstance(value, list):
        yield len(value)
    else:
        return
    for item in value:
        yield from _list_sizes(item)


def _literal_ids(case: Case) -> Iterator[tuple[str, str]]:
    """Each integer id the case writes literally: a number-only path segment or query
    value, or an ``id``/``*_id`` field of a body or expected ``json``."""
    if case.http is None:
        return
    steps = [*case.http.before, case.http]
    for step in steps:
        url = urlsplit(step.path)
        values = [*url.path.split("/"), *(v for _k, v in parse_qsl(url.query))]
        yield from (("path", v) for v in values if v.isdigit())
        yield from (("body", v) for v in _id_fields(step.body))
        select = getattr(step, "select", None)
        yield from (("select", v) for v in _id_fields(select.where if select else None))
    yield from (("json", v) for v in _id_fields(case.http.json_subset))


def _id_fields(value: Any, key: str = "") -> Iterator[str]:
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _id_fields(item, str(name))
    elif isinstance(value, list):
        for item in value:
            yield from _id_fields(item, key)
    elif key == "id" or key.endswith("_id"):
        if isinstance(value, int) and not isinstance(value, bool):
            yield str(value)
        elif isinstance(value, str) and value.isdigit():
            yield value


def author_cases(
    settings: Project,
    ticket: Ticket,
    runner: AgentRunner,
    *,
    spec: str | None,
    home: Path,
    cancel: threading.Event,
    override_dir: Path | None = None,
) -> Authored:
    """Run the pass for ``ticket``: read-only, in the project's repository, with the spec
    and T69's evidence inventory."""
    found = sample_identifiers(settings)
    evidence = [*([found] if found else []), *collect_evidence(settings)]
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
            return done(error=f"the authoring pass ended: {result.outcome.value}{detail}")
        try:
            cases, declined, items = check_answer(
                final[-1] if final else result.summary,
                ticket,
                commands=commands,
                has_start=has_start,
                gates=gates,
            )
        except CaseError as exc:
            errors = [str(exc)]
            continue
        return done(cases=cases, declined=declined, items=items)
    return done(error="the authoring pass's answer was invalid: " + "; ".join(errors))

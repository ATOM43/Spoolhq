"""The rules an acceptance case must meet: ``check_answer`` applies them when the cases are
written, the run loop to the file on main before it runs one (T94).

A refused case is ``impossible`` when no correct work can pass it, whoever wrote it: a
request with no app to send it to, a command that may not run, an ``id`` read from a list.
The other rules catch a case that probably checks the wrong thing; a person who wrote one
may have had a reason. Pure: only the case and the ticket are read, nothing is run.
"""

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl

from spoolhq.services.gates import STEP_REF, Case, HttpCase, command_refusal
from spoolhq.services.planner.criteria import (
    DeclaredCommands,
    fixed_ids,
    interface_commands,
    list_routes,
    literal_numbers,
    returns_list,
)
from spoolhq.services.tickets import Ticket

MAX_LIST = 3
"""The longest expected ``json`` list a case may hold unless the ticket states its length."""
NO_START = "no start command, so no http case can run"
MATCHES_ANYTHING = "its json expects {}, which matches any object; name at least one field"


@dataclass(frozen=True)
class Refusal:
    reason: str
    impossible: bool
    """No correct work can pass the case."""


def case_refusals(
    case: Case, ticket: Ticket, *, commands: Sequence[str], has_start: bool
) -> list[Refusal]:
    """Every rule ``case`` breaks. ``commands`` are the implementer's; ``has_start``: the
    project has a command that starts the app."""
    if case.command is not None:
        why = _not_allowed(case.command.argv, commands, interface_commands(ticket))
        return [Refusal(why, impossible=True)] if why else []
    if case.http is None:  # pragma: no cover - a case has exactly one kind
        return []
    found = [] if has_start else [Refusal(NO_START, impossible=True)]
    if why := _id_from_list(case.http, list_routes(ticket)):
        found.append(Refusal(why, impossible=True))
    text = f"{ticket.meta.title}\n{ticket.text}"
    unfixed = _unfixed(case.http, fixed_ids(text), literal_numbers(text))
    found += [Refusal(why, impossible=False) for why in unfixed]
    if _holds_empty_object(case.http.json_subset):
        found.append(Refusal(MATCHES_ANYTHING, impossible=False))
    return found


def case_refusal(
    case: Case, ticket: Ticket, *, commands: Sequence[str], has_start: bool
) -> Refusal | None:
    """The rule ``case`` breaks, an impossible one before any other; ``None`` when it may run."""
    found = case_refusals(case, ticket, commands=commands, has_start=has_start)
    return next((r for r in found if r.impossible), found[0] if found else None)


def _not_allowed(
    argv: Sequence[str], commands: Sequence[str], declared: DeclaredCommands
) -> str | None:
    """Why the command may not run: the interface's own gap when it declares the program's
    command only with a placeholder, else that it is not one of the project's."""
    refused = command_refusal(argv, commands, declared.exact)
    if refused is None:
        return None
    return next((why for c, why in declared.unusable if c.split()[0] == argv[0]), refused)


def _holds_empty_object(value: Any) -> bool:
    if isinstance(value, dict):
        return not value or any(map(_holds_empty_object, value.values()))
    return isinstance(value, list) and any(map(_holds_empty_object, value))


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


def _unfixed(http: HttpCase, fixed: set[str], stated: set[str]) -> list[str]:
    """A literal id the ticket doesn't fix (in a path or after ``id``), and an expected
    ``json`` list longer than three items whose length the ticket doesn't state: the
    evidence shows only an excerpt of a list, so a whole one can't come from it."""
    problems = [
        f"the id {value} in its {where} is not fixed by the ticket;"
        " take it from an earlier step with {{stepN.id}} or a `select`, or decline the item"
        for where, value in _literal_ids(http)
        if value not in fixed
    ]
    problems += [
        f"its json expects a list of {size} items and the ticket doesn't"
        f" state {size}; evidence lists are excerpts, so expect at most {MAX_LIST} items"
        for size in _list_sizes(http.json_subset)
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


def _literal_ids(http: HttpCase) -> Iterator[tuple[str, str]]:
    """Each integer id the case writes literally: a number-only path segment or query
    value, or an ``id``/``*_id`` field of a body or expected ``json``."""
    steps = [*http.before, http]
    for step in steps:
        # Not urlsplit: it raises on a path like `//[`, and a file on main may hold one.
        path, _, query = step.path.partition("#")[0].partition("?")
        values = [*path.split("/"), *(v for _k, v in parse_qsl(query))]
        yield from (("path", v) for v in values if v.isdigit())
        yield from (("body", v) for v in _id_fields(step.body))
        select = getattr(step, "select", None)
        yield from (("select", v) for v in _id_fields(select.where if select else None))
    yield from (("json", v) for v in _id_fields(http.json_subset))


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

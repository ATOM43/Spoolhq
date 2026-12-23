"""A ticket's acceptance cases: one YAML file per ticket, ``<acceptance_dir>/<ticket>.yaml``.

A case is exactly one of two kinds, declarative and with nothing evaluated:

- ``http``: method, path, optional JSON body, the expected status and an expected
  response (``json``): objects by the fields they name, lists by length and item by item
  (``subset_mismatch``).
  Optional ``before`` requests run first, in order, and must only not fail; a later
  step's path, body or ``json`` may use ``{{stepN.id}}``, the ``id`` field of step N's
  JSON response (steps count from 1, ``before`` first). A ``before`` step whose response
  is a list may ``select`` the one element matching a flat ``where`` and bind one of its
  scalar fields ``as`` a name, which a later step's path or body uses as ``{{name}}``
  (decision 669). No other variable;
- ``command``: an argument list, the expected exit code and a substring that stdout
  must contain.

``items`` breaks a "Done when" item into its assertions, and each of the item's cases names
the ones it proves in ``asserts``, counted from 1. Code only counts them
(``runner.gate_checked``); a file from before T100 has neither. An item's ``gate_asserts``
says the same for the other gates: gate name to the assertions its passing proves.

``declined`` lists the "Done when" items the authoring pass found no case could check,
with why; the gate reports ``not_checked`` for them.

``resolved`` lists the items SpoolHQ's block resolver changed on this branch (T95), with
the ticket's text and the text judged instead; no gate decides those again.

The file is untrusted (written by an agent, editable by anyone): it is parsed with
ruamel's safe loader and validated here; nothing in it is ever run through a shell.
See ``docs/gates.md#acceptance``.
"""

import hashlib
import io
import json
import re
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from spoolhq.services.gates.model import ACCEPTANCE

DEFAULT_ACCEPTANCE_DIR = "tests/acceptance"
MAX_CASES = 50
MAX_FILE_BYTES = 256_000
MAX_STEPS = 10
HEADER = (
    "# Acceptance cases for {ticket}, committed by SpoolHQ before the ticket runs.\n"
    "# You may edit them until then; the implementer may not change this file.\n"
)
WRITTEN = "# spoolhq-sha256: {digest}\n"
"""The last header line: the hash of the rest. A file whose rest no longer matches was
edited by someone, and re-authoring keeps it."""
STEP_REF = re.compile(r"\{\{step(\d+)\.id\}\}")
NAME = r"[a-z][a-z0-9_]*"
BIND_REF = re.compile(rf"\{{\{{({NAME})\}}\}}")
"""``{{name}}``: a value a ``select`` bound (``[a-z][a-z0-9_]*``)."""
_REF = re.compile(rf"\{{\{{(step\d+\.id|{NAME})\}}\}}")
_STAND_IN = "spoolhq-ref-{}-fer"
_STAND_IN_RE = re.compile(r"spoolhq-ref-([a-z0-9_.]+)-fer")
Text = Annotated[str, StringConstraints(min_length=1, max_length=2_000)]


class CaseError(ValueError):
    """The file isn't valid YAML or isn't a valid case list; the message says where."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class HttpStep(_Strict):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
    path: Annotated[str, StringConstraints(pattern=r"^/[^\s]*$", max_length=2_000)]
    """Starts with ``/``; the runner adds the address of the app it started."""
    body: Any = None
    """Sent as JSON when set."""


class Select(_Strict):
    """Pick the one element of a list response that ``where`` matches and bind its
    ``field`` as ``{{<as>}}``. Nothing else: no operators, nesting, index or expression."""

    where: dict[Text, Any] = Field(min_length=1, max_length=10)
    """Field to literal scalar; an element matches by the json rule (key, value and type)."""
    field: Text
    as_: Annotated[str, StringConstraints(pattern=rf"^{NAME}$", max_length=64)] = Field(alias="as")

    @model_validator(mode="after")
    def _flat(self) -> "Select":
        if nested := [key for key, value in self.where.items() if isinstance(value, dict | list)]:
            raise ValueError(f"where.{nested[0]} must be a literal value, not an object or list")
        if re.fullmatch(r"step\d+", self.as_):
            raise ValueError(f"'as: {self.as_}' collides with the {{{{stepN.id}}}} names")
        return self


class BeforeStep(HttpStep):
    select: Select | None = None
    """Runs on this step's response once it succeeded; the response must be a list."""


class HttpCase(HttpStep):
    before: list[BeforeStep] = Field(default=[], max_length=MAX_STEPS)
    """Requests run first, in order; each must only not fail (no error, status < 400)."""
    status: int = Field(ge=100, le=599)
    json_subset: Any = Field(default=None, alias="json")
    """The response's JSON must contain this: every named field, recursively."""

    @model_validator(mode="after")
    def _earlier_steps(self) -> "HttpCase":
        steps = [*self.before, self]
        for number, step in enumerate(steps, 1):
            used = [step.path, json.dumps(step.body)]
            used += [json.dumps(self.json_subset)] if step is self else []
            for ref in STEP_REF.finditer(" ".join(used)):
                if not 1 <= int(ref[1]) < number:
                    raise ValueError(f"step {number} uses {ref[0]}, not an earlier step")
        _check_bindings(self)
        return self


def _check_bindings(case: HttpCase) -> None:
    """Each ``{{name}}`` is bound by an earlier step's ``select`` and fills a whole body
    value or part of a path, nowhere else; each ``as`` is bound once."""
    bound: set[str] = set()
    for number, step in enumerate([*case.before, case], 1):
        for ref in BIND_REF.finditer(step.path):
            if ref[1] not in bound:
                raise ValueError(f"step {number} uses {ref[0]}, which no earlier step binds")
        for text in _strings(step.body):
            for ref in BIND_REF.finditer(text):
                if ref[1] not in bound:
                    raise ValueError(f"step {number} uses {ref[0]}, which no earlier step binds")
                if text != ref[0]:
                    raise ValueError(
                        f"step {number}'s body puts {ref[0]} inside {text!r}; a bound value"
                        " must be a whole body value"
                    )
        if isinstance(step, BeforeStep) and step.select is not None:
            if step.select.as_ in bound:
                raise ValueError(f"step {number} binds '{step.select.as_}' a second time")
            bound.add(step.select.as_)
    if used := BIND_REF.search(" ".join(_strings(case.json_subset))):
        raise ValueError(f"json uses {used[0]}; a bound value is only for a path or a body")


def _strings(value: Any) -> list[str]:
    """Every string in ``value``, keys included."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    if isinstance(value, dict):
        return [text for pair in value.items() for item in pair for text in _strings(item)]
    return []


class CommandCase(_Strict):
    argv: list[Text] = Field(min_length=1, max_length=100)
    exit_code: int = 0
    stdout: Text
    """A substring stdout must contain."""


class Case(_Strict):
    name: Text
    item: int = Field(ge=1)
    """The "Done when" item it checks, numbered from 1."""
    asserts: list[int] | None = None
    """The item's assertions it proves, counted from 1; ``None`` only where the item has no
    ``items`` entry. Checked by ``CaseFile``, which knows how many there are."""
    http: HttpCase | None = None
    command: CommandCase | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> "Case":
        if (self.http is None) == (self.command is None):
            raise ValueError("a case has exactly one of 'http' or 'command'")
        return self


class Declined(_Strict):
    item: int = Field(ge=1)
    reason: Text


class ItemAssertions(_Strict):
    item: int = Field(ge=1)
    assertions: list[Annotated[str, StringConstraints(min_length=1, max_length=500)]] = Field(
        min_length=1, max_length=20
    )
    """Each one thing the item claims; together, what the item says and nothing more."""
    gate_asserts: dict[Text, list[int]] = Field(default={}, max_length=20)
    """Gate name to the assertions its passing result proves, counted from 1. Checked by
    ``CaseFile``; a gate not listed proves none of them."""


class Resolved(_Strict):
    """A "Done when" item the block resolver changed, or whose cases it changed (T95)."""

    item: int = Field(ge=1)
    was: Text | None = None
    """The ticket file's own text, which stays as written there; an item that no longer
    reads like this was edited since, and ``text`` doesn't apply."""
    text: Text | None = None
    """The text judged instead; ``None`` when only its cases changed."""


class CaseFile(_Strict):
    ticket: Text
    items: list[ItemAssertions] = Field(default=[], max_length=MAX_CASES)
    cases: list[Case] = Field(max_length=MAX_CASES)
    declined: list[Declined] = Field(default=[], max_length=MAX_CASES)
    resolved: list[Resolved] = Field(default=[], max_length=MAX_CASES)

    @model_validator(mode="after")
    def _asserts(self) -> "CaseFile":
        counts = {entry.item: len(entry.assertions) for entry in self.items}
        problems = [] if len(counts) == len(self.items) else ["items lists an item twice"]
        for entry in self.items:
            for gate, indexes in entry.gate_asserts.items():
                if why := _gate_problem(gate, indexes, entry):
                    problems.append(f"item {entry.item}, gate {gate!r}: {why}")
        for case in self.cases:
            if why := _asserts_problem(case, counts.get(case.item)):
                problems.append(f"case {case.name!r}: {why}")
        if problems:
            raise ValueError("; ".join(problems))
        return self


def _asserts_problem(case: Case, count: int | None) -> str | None:
    """Why ``case.asserts`` doesn't fit an item with ``count`` assertions (``None``: the
    file gives none), or ``None``."""
    if case.asserts is None:
        if count is None:
            return None
        return f"item {case.item} has assertions, so 'asserts' must name the ones it proves"
    return _index_problem("asserts", case.asserts, case.item, count or 0)


def _gate_problem(gate: str, indexes: list[int], entry: ItemAssertions) -> str | None:
    if gate == ACCEPTANCE:
        return "the acceptance gate proves what its cases' 'asserts' say; leave it out"
    return _index_problem("gate_asserts", indexes, entry.item, len(entry.assertions))


def _index_problem(field: str, indexes: list[int], item: int, count: int) -> str | None:
    if not indexes:
        return f"'{field}' is empty; name at least one assertion"
    if len(set(indexes)) != len(indexes):
        return f"'{field}' names an assertion twice"
    if wrong := [index for index in indexes if not 1 <= index <= count]:
        return f"'{field}' {wrong[0]} is out of range: item {item} has {count} assertions"
    return None


def case_path(acceptance_dir: str, ticket_id: str) -> str:
    """The repo-relative POSIX path of a ticket's case file."""
    return str(PurePosixPath(acceptance_dir.strip("/") or ".") / f"{ticket_id}.yaml")


def _errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc']) or 'file'}: {error['msg']}"
        for error in exc.errors()[:5]
    )


def load_yaml(text: str) -> Any:
    """``text`` through the safe loader, with ``{{stepN.id}}`` and ``{{name}}`` read the same
    quoted or not: unquoted, their braces would start a flow mapping. Raises YAMLError."""
    data = YAML(typ="safe", pure=True).load(_REF.sub(lambda m: _STAND_IN.format(m[1]), text))
    return _restore(data)


def _restore(value: Any) -> Any:
    if isinstance(value, str):
        return _STAND_IN_RE.sub(lambda m: f"{{{{{m[1]}}}}}", value)
    if isinstance(value, list):
        return [_restore(item) for item in value]
    if isinstance(value, dict):
        return {_restore(key): _restore(item) for key, item in value.items()}
    return value


def parse_cases(text: str, ticket_id: str) -> tuple[Case, ...]:
    """The cases in ``text``; CaseError if it doesn't parse or names another ticket."""
    return tuple(parse_case_file(text, ticket_id).cases)


def parse_case_file(text: str, ticket_id: str) -> CaseFile:
    """The whole file in ``text``: its cases and declined items; CaseError as above."""
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise CaseError(f"more than {MAX_FILE_BYTES:,} bytes")
    try:
        data = load_yaml(text)
    except YAMLError as exc:
        raise CaseError(f"not valid YAML: {exc}") from None
    try:
        parsed = CaseFile.model_validate(data)
    except ValidationError as exc:
        raise CaseError(_errors(exc)) from None
    if parsed.ticket != ticket_id:
        raise CaseError(f"the file is for {parsed.ticket}, not {ticket_id}")
    return parsed


def load_cases(root: Path, acceptance_dir: str, ticket_id: str) -> CaseFile | None:
    """The ticket's case file under ``root`` (a worktree or the repo); ``None`` with no file.
    CaseError for a file that is there but invalid, a symlink or not a file."""
    path = root / case_path(acceptance_dir, ticket_id)
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        raise CaseError(f"{case_path(acceptance_dir, ticket_id)} is not a regular file")
    return parse_case_file(path.read_text(encoding="utf-8", errors="replace"), ticket_id)


def _digest(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def dump_cases(
    ticket_id: str,
    cases: tuple[Case, ...],
    declined: tuple[Declined, ...] = (),
    items: tuple[ItemAssertions, ...] = (),
    resolved: tuple[Resolved, ...] = (),
) -> str:
    """The file SpoolHQ commits: a header ending in the hash of the rest, then the items'
    assertions, the cases, the declined and the resolved items, in a stable form."""
    data: dict[str, Any] = {"ticket": ticket_id}
    if items:
        data["items"] = [entry.model_dump(exclude_defaults=True) for entry in items]
    data["cases"] = [
        case.model_dump(by_alias=True, exclude_none=True, exclude_defaults=True) for case in cases
    ]
    if declined:
        data["declined"] = [item.model_dump() for item in declined]
    if resolved:
        data["resolved"] = [entry.model_dump(exclude_none=True) for entry in resolved]
    yaml = YAML(typ="safe", pure=True)
    yaml.default_flow_style = False
    yaml.representer.sort_base_mapping_type_on_output = False
    out = io.StringIO()
    yaml.dump(data, out)
    body = out.getvalue()
    return HEADER.format(ticket=ticket_id) + WRITTEN.format(digest=_digest(body)) + body


def written_by_spoolhq(text: str) -> bool:
    """Whether ``text`` is exactly as SpoolHQ wrote it: nobody edited it since."""
    header = HEADER.format(ticket="x").count("\n")
    lines = text.splitlines(keepends=True)
    if len(lines) <= header:
        return False
    found = re.fullmatch(r"# spoolhq-sha256: ([0-9a-f]{64})\n", lines[header])
    return found is not None and found[1] == _digest("".join(lines[header + 1 :]))

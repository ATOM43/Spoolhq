"""A ticket's acceptance cases: one YAML file per ticket, ``<acceptance_dir>/<ticket>.yaml``.

A case is exactly one of two kinds, declarative and with nothing evaluated:

- ``http``: method, path, optional JSON body, the expected status and an expected
  response subset (``json``): the fields it names must match, others are ignored;
- ``command``: an argument list, the expected exit code and a substring that stdout
  must contain.

The file is untrusted (written by an agent, editable by anyone): it is parsed with
ruamel's safe loader and validated here; nothing in it is ever run through a shell.
See ``docs/gates.md#acceptance``.
"""

import io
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

DEFAULT_ACCEPTANCE_DIR = "tests/acceptance"
MAX_CASES = 50
MAX_FILE_BYTES = 256_000
HEADER = (
    "# Acceptance cases for {ticket}, committed by SpoolHQ before the ticket runs.\n"
    "# You may edit them until then; the implementer may not change this file.\n"
)
Text = Annotated[str, StringConstraints(min_length=1, max_length=2_000)]


class CaseError(ValueError):
    """The file isn't valid YAML or isn't a valid case list; the message says where."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class HttpCase(_Strict):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
    path: Annotated[str, StringConstraints(pattern=r"^/[^\s]*$", max_length=2_000)]
    """Starts with ``/``; the runner adds the address of the app it started."""
    body: Any = None
    """Sent as JSON when set."""
    status: int = Field(ge=100, le=599)
    json_subset: Any = Field(default=None, alias="json")
    """The response's JSON must contain this: every named field, recursively."""


class CommandCase(_Strict):
    argv: list[Text] = Field(min_length=1, max_length=100)
    exit_code: int = 0
    stdout: Text
    """A substring stdout must contain."""


class Case(_Strict):
    name: Text
    item: int = Field(ge=1)
    """The "Done when" item it checks, numbered from 1."""
    http: HttpCase | None = None
    command: CommandCase | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> "Case":
        if (self.http is None) == (self.command is None):
            raise ValueError("a case has exactly one of 'http' or 'command'")
        return self


class CaseFile(_Strict):
    ticket: Text
    cases: list[Case] = Field(max_length=MAX_CASES)


def case_path(acceptance_dir: str, ticket_id: str) -> str:
    """The repo-relative POSIX path of a ticket's case file."""
    return str(PurePosixPath(acceptance_dir.strip("/") or ".") / f"{ticket_id}.yaml")


def _errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc']) or 'file'}: {error['msg']}"
        for error in exc.errors()[:5]
    )


def parse_cases(text: str, ticket_id: str) -> tuple[Case, ...]:
    """The cases in ``text``; CaseError if it doesn't parse or names another ticket."""
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise CaseError(f"more than {MAX_FILE_BYTES:,} bytes")
    try:
        data = YAML(typ="safe", pure=True).load(text)
    except YAMLError as exc:
        raise CaseError(f"not valid YAML: {exc}") from None
    try:
        parsed = CaseFile.model_validate(data)
    except ValidationError as exc:
        raise CaseError(_errors(exc)) from None
    if parsed.ticket != ticket_id:
        raise CaseError(f"the file is for {parsed.ticket}, not {ticket_id}")
    return tuple(parsed.cases)


def load_cases(root: Path, acceptance_dir: str, ticket_id: str) -> tuple[Case, ...] | None:
    """The ticket's cases under ``root`` (a worktree or the repo); ``None`` with no file.
    CaseError for a file that is there but invalid, a symlink or not a file."""
    path = root / case_path(acceptance_dir, ticket_id)
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        raise CaseError(f"{case_path(acceptance_dir, ticket_id)} is not a regular file")
    return parse_cases(path.read_text(encoding="utf-8", errors="replace"), ticket_id)


def dump_cases(ticket_id: str, cases: tuple[Case, ...]) -> str:
    """The file SpoolHQ commits: a header and the cases, in a stable form."""
    data = {
        "ticket": ticket_id,
        "cases": [case.model_dump(by_alias=True, exclude_none=True) for case in cases],
    }
    yaml = YAML(typ="safe", pure=True)
    yaml.default_flow_style = False
    yaml.representer.sort_base_mapping_type_on_output = False
    out = io.StringIO()
    yaml.dump(data, out)
    return HEADER.format(ticket=ticket_id) + out.getvalue()

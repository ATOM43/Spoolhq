"""``spoolhq-template.yaml``: what a template tells SpoolHQ about itself.

It sits at the template root (and is never copied into the generated project): the
template's name, a description for the planner and the ``install``, ``lint`` and
``test`` commands the gates run, with the same no-shell rule as ``project.yaml``, and
optionally the coverage report its test command writes, its coverage floor and its ``format``,
``format_check``, ``smoke``, ``start`` and ``lock`` commands.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError
from ruamel.yaml.error import MarkedYAMLError, YAMLError

from spoolhq.services.gates import check_gate_command
from spoolhq.services.projects.errors import format_errors
from spoolhq.services.projects.model import PathPattern, check_slug
from spoolhq.services.projects.yaml_io import loader, to_plain

CONTRACT_FILE = "spoolhq-template.yaml"
MAX_DESCRIPTION = 2_000
MAX_SUMMARY = 120
REQUIRED_COMMANDS = ("install", "lint", "test")


class TemplateError(Exception):
    """A template can't be used: bad source, bad contract, unsafe features or a failed
    generation. The message says which template and why."""


def _check_command(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be empty")
    return check_gate_command(value)


def _check_description(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be empty")
    if len(value) > MAX_DESCRIPTION:
        raise ValueError(f"must be at most {MAX_DESCRIPTION:,} characters, got {len(value):,}")
    return value


def _check_summary(value: str) -> str:
    if not value.strip() or "\n" in value.strip():
        raise ValueError("must be one non-empty line")
    if len(value.strip()) > MAX_SUMMARY:
        raise ValueError(f"must be at most {MAX_SUMMARY} characters, got {len(value.strip())}")
    return value.strip()


Command = Annotated[str, AfterValidator(_check_command)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TemplateCommands(_Strict):
    install: Command
    lint: Command
    test: Command
    dev: Command | None = None
    format: Command | None = None
    format_check: Command | None = None
    """The formatter in check mode: exits non-zero when files would change, alters none."""
    smoke: Command | None = None
    start: Command | None = None
    """Starts the app without reload on the port given as its last argument and keeps
    running until stopped."""
    lock: Command | None = None
    """Resolves the manifests and rewrites the lockfiles (T97); SpoolHQ runs it outside the
    agent's sandbox after a manifest change, never the agent."""

    def gates(self) -> dict[str, str]:
        """The commands the gates run, as ``project.yaml``'s ``commands``."""
        names = (*REQUIRED_COMMANDS, "smoke") if self.smoke else REQUIRED_COMMANDS
        return {name: getattr(self, name) for name in names}


class TemplateContract(_Strict):
    name: Annotated[str, AfterValidator(check_slug)]
    description: Annotated[str, AfterValidator(_check_description)]
    summary: Annotated[str, AfterValidator(_check_summary)] | None = None
    """One line for the app's template cards."""
    commands: TemplateCommands
    coverage_report: PathPattern | None = None
    """The report its test command writes, set as ``gates.coverage_report``."""
    coverage_floor: float | None = Field(default=None, ge=0, le=100)
    """The total no ticket may go below, set as ``gates.coverage_floor``."""
    sample_data: PathPattern | None = None
    """The folder of sample data it ships, set as ``context.sample_data_dir``."""
    acceptance_dir: PathPattern | None = None
    """Where its projects keep acceptance cases, set as ``gates.acceptance_dir``."""
    ui_report: bool = False
    """Its smoke command reports on the UI's pages, set as ``gates.smoke.ui_report``."""


def contract_settings(contract: TemplateContract) -> dict[str, dict[str, Any]]:
    """What a project gets from its template in ``project.yaml`` besides the commands, by
    section."""
    gates: dict[str, Any] = {
        name: value
        for name in ("coverage_report", "coverage_floor", "acceptance_dir")
        if (value := getattr(contract, name)) is not None
    }
    if contract.ui_report:
        gates["smoke"] = {"ui_report": True}
    found: dict[str, dict[str, Any]] = {"gates": gates} if gates else {}
    if contract.sample_data is not None:
        found["context"] = {"sample_data_dir": contract.sample_data}
    return found


def _message(line: str, label: str) -> str:
    prefix = f"template {label!r}: {CONTRACT_FILE}"
    for command in REQUIRED_COMMANDS:
        if line == f"commands.{command}: field required":
            return (
                f"{prefix} has no {command!r} command; "
                "every template must declare install, lint and test"
            )
    return f"{prefix}: {line}"


def parse_contract(data: Any, label: str) -> TemplateContract:
    """Validate parsed YAML; TemplateError lists every problem, one line each."""
    if not isinstance(data, Mapping):
        raise TemplateError(f"template {label!r}: {CONTRACT_FILE}: expected a mapping")
    try:
        return TemplateContract.model_validate(to_plain(data))
    except ValidationError as exc:
        lines = format_errors(exc, TemplateContract, prefix=None)
        raise TemplateError("\n".join(_message(line, label) for line in lines)) from exc


def load_contract(root: Path, label: str) -> TemplateContract:
    """Read and validate ``<root>/spoolhq-template.yaml``."""
    path = root / CONTRACT_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise TemplateError(
            f"template {label!r}: no {CONTRACT_FILE} at the template root; "
            "every template must have one (docs/templates.md)"
        ) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise TemplateError(f"template {label!r}: cannot read {CONTRACT_FILE}: {exc}") from exc
    try:
        data = loader().load(text)
    except MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        where = f"line {mark.line + 1}, column {mark.column + 1}: " if mark else ""
        problem = exc.problem or exc.context or "invalid YAML"
        raise TemplateError(f"template {label!r}: {CONTRACT_FILE}: {where}{problem}") from exc
    except YAMLError as exc:
        raise TemplateError(f"template {label!r}: {CONTRACT_FILE}: invalid YAML: {exc}") from exc
    return parse_contract(data, label)

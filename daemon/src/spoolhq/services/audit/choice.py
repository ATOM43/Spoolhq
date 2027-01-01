"""What the user decided about an audit: the findings to leave out and the structure to aim for.
``<run data>/.spoolhq/audit/choice.json``; later audits keep to it."""

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from spoolhq.services.audit.model import LINE_MAX, SUMMARY_MAX, Report, Target, TargetFolder
from spoolhq.services.audit.store import AUDIT_DIR, last_reports
from spoolhq.services.audit.text import without_secrets
from spoolhq.services.planner import plain
from spoolhq.services.projects import ProjectError, write_if_match
from spoolhq.services.projects.yaml_io import write_atomic

CHOICE_FILE = f"{AUDIT_DIR}/choice.json"


class ChoiceError(ProjectError):
    """It can't be read, or not be chosen so; the message says why."""


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    leave_out: list[Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")]] = Field(default_factory=list)
    """The ids of the findings that don't count."""
    target: Target | None = None
    """The structure as the user wants it; null: as the last report proposes it."""
    confirmed: bool = False
    """The agent of the next audit gets ``target`` and proposes no other one."""


def choice_data(run_data: Path) -> bytes:
    """Empty when nothing was decided yet."""
    path = run_data / CHOICE_FILE
    return path.read_bytes() if path.exists() else b""


def read_choice(run_data: Path) -> Choice:
    """Raises ChoiceError for a damaged file: taking it as empty would forget what it says."""
    try:
        data = choice_data(run_data)
        return Choice.model_validate_json(data) if data else Choice()
    except (OSError, ValidationError):
        raise ChoiceError(
            f"{CHOICE_FILE} in the project's run data can't be read. Repair or delete it"
        ) from None


def clean_target(target: Target) -> Target:
    """Each text as one plain line without secrets."""

    def line(text: str, limit: int) -> str:
        return plain(without_secrets(text), limit)

    return Target(
        keep=target.keep,
        summary=line(target.summary, SUMMARY_MAX),
        folders=[
            TargetFolder(path=folder.path, what=line(folder.what, LINE_MAX))
            for folder in target.folders
        ],
        rules=[text for rule in target.rules if (text := line(rule, LINE_MAX))],
    )


def _ids(report: Report | None) -> set[str]:
    if report is None:
        return set()
    return {item.id for item in report.findings} | {
        key for ids in report.left_out.values() for key in ids
    }


def save_choice(run_data: Path, choice: Choice, if_match: str) -> str:
    """Keep ``choice`` when the file is still the one with the ETag ``if_match``; its new ETag.
    Raises EditConflict, or ChoiceError for an unknown finding or nothing to confirm."""

    def write() -> None:
        before = read_choice(run_data)
        report = next(iter(last_reports(run_data)), None)
        if unknown := set(choice.leave_out) - _ids(report) - set(before.leave_out):
            raise ChoiceError(f"The last audit has no finding {min(unknown)}")
        target = choice.target
        if target is None and choice.confirmed:
            target = report.target if report else None
            if target is None:
                raise ChoiceError("No audit proposed a structure yet, so there is none to confirm")
        kept = Choice(
            leave_out=list(dict.fromkeys(choice.leave_out)),
            target=target and clean_target(target),
            confirmed=choice.confirmed,
        )
        path = run_data / CHOICE_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, kept.model_dump_json(indent=1) + "\n")

    return write_if_match(run_data, lambda: choice_data(run_data), if_match, write)


def take_all(choice: Choice, report: Report) -> Choice:
    """For a run that nobody attends: every finding counts that the user didn't leave out
    before, and the proposed structure is taken as it is."""
    target = choice.target if choice.confirmed else report.target
    return choice.model_copy(update={"target": target, "confirmed": target is not None})

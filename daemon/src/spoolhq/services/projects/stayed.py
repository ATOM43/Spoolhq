"""``<run data>/.spoolhq/plan-stayed.json``: the user had wanted the plan in the repository, and
why it stayed on this machine when the project was opened or created (T172). It goes when the plan
is moved there or the user dismisses the line that says it."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from spoolhq.services.projects.yaml_io import write_atomic

STAYED_FILE = ".spoolhq/plan-stayed.json"


class _Stayed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    reason: str


def why_stayed(run_data: Path) -> str | None:
    """The reason, untrusted: it may name files. None without one and for a damaged file."""
    try:
        return _Stayed.model_validate_json((run_data / STAYED_FILE).read_bytes()).reason
    except (OSError, ValidationError):  # only a notice
        return None


def keep_stayed(run_data: Path, reason: str) -> None:
    path = run_data / STAYED_FILE
    path.parent.mkdir(exist_ok=True)
    write_atomic(path, _Stayed(reason=reason).model_dump_json(indent=2) + "\n")


def forget_stayed(run_data: Path) -> None:
    (run_data / STAYED_FILE).unlink(missing_ok=True)

"""What this machine knows about approved tickets of a plan in the repository: their status
and the tracker's reference, in ``<workspace>/.spoolhq/ticket-state.json``.

A ticket without an entry is ``ready``. An entry whose ticket is gone is kept and ignored, so
a ticket that comes back is what it was. Change the file only under the locks that every
ticket change takes: a change reads the whole file and writes it again.
"""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from spoolhq.core.ids import check_ticket_id
from spoolhq.services.projects.errors import format_errors
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.tickets.errors import TicketError

STATE_FILE = ".spoolhq/ticket-state.json"


def _checked_id(value: str) -> str:
    check_ticket_id(value)
    return value


class DamagedState(TicketError):
    """The state file can't be read. The message starts with its path."""

    def __init__(self, path: Path, why: str) -> None:
        super().__init__(f"{path} is damaged, so no ticket's status is known: {why}")
        self.path = path


class TicketState(BaseModel):
    """What the approved ticket's file doesn't say."""

    model_config = ConfigDict(extra="forbid", strict=True)

    status: Literal["ready", "running", "awaiting_approval", "blocked", "done"] = "ready"
    tracker_ref: str | None = None


class _StateFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    tickets: dict[Annotated[str, AfterValidator(_checked_id)], TicketState] = Field(
        default_factory=dict
    )


def read_states(run_data: Path) -> dict[str, TicketState]:
    """The entry of each ticket. A file that can't be read or is damaged is an error that
    names it: taking it for empty would start finished tickets again."""
    path = run_data / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return _StateFile.model_validate(data).tickets
    except FileNotFoundError:
        return {}
    except ValidationError as exc:
        why = "; ".join(format_errors(exc, _StateFile, prefix=None))
    except (OSError, ValueError, RecursionError) as exc:  # ValueError: not UTF-8, or not JSON
        why = str(exc)
    raise DamagedState(path, why)


def write_state(run_data: Path, ticket_id: str, state: TicketState) -> Path:
    """Set the entry of ``ticket_id``, atomically."""
    states = {**read_states(run_data), ticket_id: state}
    path = run_data / STATE_FILE
    path.parent.mkdir(exist_ok=True)
    text = _StateFile(tickets=dict(sorted(states.items()))).model_dump_json(indent=2)
    write_atomic(path, text + "\n")
    return path

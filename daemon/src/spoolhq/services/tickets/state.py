"""What this machine knows about approved tickets of a plan in the repository: their status
and the tracker's reference, in ``<workspace>/.spoolhq/ticket-state.json``.

A ticket without an entry is ``ready``. ``done`` is never written here, and ignored in a file
from before T138: the repository says it (``done.py``). An entry whose ticket is gone is kept
and ignored, so a ticket that comes back is what it was. Change the file only under the locks
that every ticket change takes: a change reads the whole file and writes it again.
"""

import json
from collections.abc import Callable, Mapping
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

    # "done" only in memory, and in an old file.
    status: Literal["ready", "running", "awaiting_approval", "blocked", "done"] = "ready"
    tracker_ref: str | None = None


class _StateFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    tickets: dict[Annotated[str, AfterValidator(_checked_id)], TicketState] = Field(
        default_factory=dict
    )


def _not_done(states: Mapping[str, TicketState]) -> dict[str, TicketState]:
    return {
        ticket_id: TicketState(tracker_ref=s.tracker_ref) if s.status == "done" else s
        for ticket_id, s in states.items()
    }


def read_states(run_data: Path) -> dict[str, TicketState]:
    """The entry of each ticket. A file that can't be read or is damaged is an error that
    names it: taking it for empty would start finished tickets again."""
    path = run_data / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return _not_done(_StateFile.model_validate(data).tickets)
    except FileNotFoundError:
        return {}
    except ValidationError as exc:
        why = "; ".join(format_errors(exc, _StateFile, prefix=None))
    except (OSError, ValueError, RecursionError) as exc:  # ValueError: not UTF-8, or not JSON
        why = str(exc)
    raise DamagedState(path, why)


def write_states(run_data: Path, new: Mapping[str, TicketState]) -> Callable[[], object]:
    """Set the entry of each ticket in ``new``, all of them at once; how to take it back."""
    states = {**read_states(run_data), **_not_done(new)}
    states = {ticket_id: state for ticket_id, state in states.items() if state != TicketState()}
    path = run_data / STATE_FILE
    before = path.read_bytes() if path.exists() else None
    path.parent.mkdir(exist_ok=True)
    said = {name: s.model_dump(exclude_defaults=True) for name, s in sorted(states.items())}
    write_atomic(path, json.dumps({"tickets": said}, indent=2, ensure_ascii=False) + "\n")
    if before is None:
        return lambda: path.unlink(missing_ok=True)
    return lambda: path.write_bytes(before)

"""``<workspace>/.spoolhq/move.json``: the plan is being moved, or a move was cut short (T159).

``services/moving`` writes it before a move changes anything and removes it at the end. While
it is there nothing of the project runs: ``workspace.settings_to_run`` asks here.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from spoolhq.services.projects import yaml_io
from spoolhq.services.projects.errors import ProjectError, move_command

MOVE_FILE = ".spoolhq/move.json"
Place = Literal["machine", "repository"]


class OpenMove(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    to: Place
    files: dict[str, str]
    """Path in ``.spoolhq/`` → ``digest`` of the file there: what a move into the repository
    commits, or what a move out of it found."""


class MoveOpen(ProjectError):
    """The plan's move isn't finished, so nothing of the project may run."""

    def __init__(self, name: str, to: Place) -> None:
        super().__init__(
            f"The move of the plan isn't finished. Move it again first: {move_command(name, to)}"
        )


class DamagedMove(ProjectError):
    """``move.json`` can't be read. The message starts with its path."""

    def __init__(self, path: Path) -> None:
        super().__init__(
            f"{path} is damaged, so SpoolHQ can't finish moving the plan. "
            "Delete it and move the plan again"
        )
        self.path = path


def digest(data: bytes) -> str:
    """Of the content, whatever git did to its line endings."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def read_move(run_data: Path) -> OpenMove | None:
    """The move that isn't finished, if any. DamagedMove when its file is damaged."""
    path = run_data / MOVE_FILE
    try:
        return OpenMove.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValidationError) as exc:
        raise DamagedMove(path) from exc


def write_move(run_data: Path, to: Place, files: Mapping[str, bytes]) -> OpenMove:
    move = OpenMove(to=to, files={path: digest(data) for path, data in files.items()})
    path = run_data / MOVE_FILE
    path.parent.mkdir(exist_ok=True)
    yaml_io.write_atomic(path, json.dumps(move.model_dump(), indent=2) + "\n")
    return move


def end_move(run_data: Path) -> None:
    (run_data / MOVE_FILE).unlink(missing_ok=True)


def check_not_moving(name: str, run_data: Path) -> None:
    """MoveOpen while a move isn't finished."""
    if (move := read_move(run_data)) is not None:
        raise MoveOpen(name, move.to)

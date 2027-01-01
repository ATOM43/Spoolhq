"""The stack commands that failed when they were last checked on their own, before any ticket
changed the code: ``<run data>/.spoolhq/commands-check.json``, only on this machine, because
an output may hold secrets. See ``docs/project-yaml.md#checking-the-commands``."""

import json
import logging
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from spoolhq.services.projects.files import edit_lock
from spoolhq.services.projects.model import Commands
from spoolhq.services.projects.yaml_io import write_atomic

logger = logging.getLogger(__name__)

CHECK_FILE = ".spoolhq/commands-check.json"
OUTPUT_CHARS = 4_000


class FailedCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    gate: Literal["install", "lint", "test"]
    command: str
    """Its text then: the entry counts only while the project's is the same."""
    status: Literal["failed", "timed_out", "error"]
    """``error``: the program wasn't found or couldn't start."""
    commit: str
    time: str
    """When it ended, in UTC (ISO 8601)."""
    output: str
    """The end of it, at most ``OUTPUT_CHARS``. Untrusted."""


_FILE = TypeAdapter(list[FailedCheck])


def _read(run_data: Path) -> list[FailedCheck]:
    try:
        return _FILE.validate_json((run_data / CHECK_FILE).read_bytes())
    except (OSError, ValidationError):  # none, or damaged: the next check says it again
        return []


def failed_checks(run_data: Path, commands: Commands) -> list[FailedCheck]:
    """The failed checks of the commands as they are now."""
    return [e for e in _read(run_data) if getattr(commands, e.gate) == e.command]


def record_checks(
    run_data: Path,
    *,
    passed: Collection[tuple[str, str]] = (),
    failed: Sequence[FailedCheck] = (),
    current: Commands | None = None,
) -> None:
    """Drop the entries of ``passed`` (gate and text) and put in ``failed``. With ``current``,
    the project's commands, entries of other texts go too. A file that can't be written only
    costs the notice, so that never fails the caller."""
    path = run_data / CHECK_FILE
    gone = {*passed, *((e.gate, e.command) for e in failed)}
    with edit_lock(run_data):
        before = _read(run_data)
        kept = [
            e
            for e in before
            if (e.gate, e.command) not in gone
            and (current is None or getattr(current, e.gate) == e.command)
        ]
        entries = [*kept, *failed]
        if entries == before:
            return
        try:
            if entries:
                path.parent.mkdir(exist_ok=True)
                write_atomic(path, json.dumps([e.model_dump() for e in entries], indent=2) + "\n")
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            extra = {"path": str(path), "error": str(exc)}
            logger.warning("cannot store the check of the commands", extra=extra)

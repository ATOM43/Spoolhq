"""``<workspace>/.spoolhq/describe.json``: ``CONTEXT.md`` was drafted from the code (T141).

While it isn't ``confirmed``, no agent gets the text (``Plan.spec_unconfirmed``). What the
user's text is worth as a whole says ``context_state.py``.
"""

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from spoolhq.services.projects import yaml_io

DESCRIBE_FILE = ".spoolhq/describe.json"


class Claim(BaseModel):
    """What the documentation says and the code doesn't show. Untrusted, one line each."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    claim: str
    source: str | None
    """The file or folder that says so; None when the one it named isn't there."""
    why: str


class FeatureText(BaseModel):
    """A feature whose text the description has only in part, or not at all. Untrusted."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    name: str
    what: str
    """In full, on one line."""


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    confirmed: bool
    commit: str
    """The commit that was described."""
    text: str
    """``text_hash`` of what SpoolHQ wrote, to tell whether the user changed it."""
    unconfirmed: list[Claim]
    shortened: list[FeatureText] = []
    left_out: list[FeatureText] = []


def text_hash(data: bytes) -> str:
    """Of the content, whatever the line endings."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def read_mark(run_data: Path) -> Mark | None:
    """None when the text is the user's own. A damaged file is a description that nobody
    confirmed, which is the safe answer."""
    try:
        return Mark.model_validate_json((run_data / DESCRIBE_FILE).read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValidationError):
        return Mark(confirmed=False, commit="", text="", unconfirmed=[])


def write_mark(run_data: Path, mark: Mark) -> None:
    path = run_data / DESCRIBE_FILE
    path.parent.mkdir(exist_ok=True)
    yaml_io.write_atomic(path, json.dumps(mark.model_dump(), indent=2) + "\n")


def drop_mark(run_data: Path) -> None:
    (run_data / DESCRIBE_FILE).unlink(missing_ok=True)

"""``project.yaml``'s ``gates.sandbox`` section (T118, docs/gates.md#sandbox)."""

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from spoolhq.core.config import home_dir
from spoolhq.core.denied_paths import CREDENTIAL_PATHS, GATE_DENIED_PATHS

NetworkGate = Literal["lint", "format", "test", "smoke"]


def _resolved(value: str) -> Path:
    if not (value.startswith("~/") or Path(value).is_absolute()):
        raise ValueError(f"must be an absolute path or start with ~/, got {value!r}")
    return Path(value).expanduser().resolve()


def _overlaps(path: Path, other: Path) -> bool:
    return path.is_relative_to(other) or other.is_relative_to(path)


class SandboxSettings(BaseModel):
    """The sandbox the project's commands run in, on Linux."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    network: list[NetworkGate] = Field(default_factory=list)
    """Gates that get the network too; ``install`` always has it."""
    write_paths: list[str] = Field(default_factory=list)
    """Writable besides the worktree, the gate cache and ``/tmp``."""
    read_paths: list[str] = Field(default_factory=list)
    """Credential files a gate may read although they are denied by default."""

    @field_validator("write_paths")
    @classmethod
    def _safe_to_write(cls, value: list[str]) -> list[str]:
        denied = [*CREDENTIAL_PATHS, *GATE_DENIED_PATHS]
        if config := os.environ.get("CLAUDE_CONFIG_DIR"):
            denied.append(config)
        for entry in value:
            path = _resolved(entry)
            if path == Path(path.anchor):
                raise ValueError(f"must not be the whole file system, got {entry!r}")
            if path == Path.home().resolve():
                raise ValueError(f"must not be the home folder, got {entry!r}")
            _refuse_spoolhq_home(path, entry)
            for name in denied:
                if _overlaps(path, Path(name).expanduser().resolve()):
                    raise ValueError(f"{entry!r} overlaps {name}, which gates may not read")
        return value

    @field_validator("read_paths")
    @classmethod
    def _safe_to_read(cls, value: list[str]) -> list[str]:
        for entry in value:
            _refuse_spoolhq_home(_resolved(entry), entry)
        return value


def _refuse_spoolhq_home(path: Path, entry: str) -> None:
    home = home_dir().resolve()
    if _overlaps(path, home):
        raise ValueError(f"{entry!r} overlaps the SpoolHQ home {home}, which holds its token")

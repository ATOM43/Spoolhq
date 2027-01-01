"""The report of an audit, its parts and its findings."""

import hashlib
from collections.abc import Iterable
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

PartName = Literal["files", "secrets", "cycles", "install", "lint", "tests", "coverage"]
PARTS: tuple[PartName, ...] = get_args(PartName)
"""In the order they are measured."""
Kind = Literal[
    "secret", "install", "test", "no_tests", "cycle", "long_file", "maybe_secret", "lint"
]
KINDS: dict[Kind, PartName] = {
    "secret": "secrets",
    "install": "install",
    "test": "tests",
    "no_tests": "tests",
    "cycle": "cycles",
    "long_file": "files",
    "maybe_secret": "secrets",
    "lint": "lint",
}
"""Each kind of finding, worst first, and the part that finds it."""
WEIGHTS: dict[Kind, int] = {kind: len(KINDS) - at for at, kind in enumerate(KINDS)}
MAX_FINDINGS = 500
MAX_FILES = 50
"""The most files of a cycle's group that its finding lists."""


class Finding(BaseModel):
    """One thing that is wrong. Its texts are from the repository, so they are untrusted."""

    model_config = ConfigDict(frozen=True)

    id: str
    """The same in every audit for the same fault, wherever in the file it is."""
    kind: Kind
    weight: int
    """Fixed by the kind; the worst is the largest."""
    number: int
    """How many lines, files or problems; it orders the findings of a kind."""
    file: str | None
    line: int | None
    text: str
    source: Literal["measured"] = "measured"
    files: tuple[str, ...] = ()
    """A cycle's group, at most 50 of it."""
    cycle: tuple[str, ...] = ()
    """The shortest cycle in the group; the last file imports the first."""


def finding(
    kind: Kind,
    file: str | None,
    rule: str,
    text: str,
    *,
    number: int = 1,
    line: int | None = None,
    files: Iterable[str] = (),
    cycle: Iterable[str] = (),
) -> Finding:
    """``rule`` is what tells two findings of a kind in a file apart. It and the file make the id:
    never a line, a number or a time."""
    key = "\0".join((kind, file or "", rule)).encode("utf-8", "surrogatepass")
    return Finding(
        id=hashlib.sha256(key).hexdigest()[:12],
        kind=kind,
        weight=WEIGHTS[kind],
        number=number,
        file=file,
        line=line,
        text=text,
        files=tuple(files)[:MAX_FILES],
        cycle=tuple(cycle),
    )


class Count(BaseModel):
    files: int = 0
    lines: int = 0


class Part(BaseModel):
    name: PartName
    state: Literal["measured", "not_measured", "failed"]
    reason: str | None = None
    """Why there is no result, or why it isn't the whole one."""
    complete: bool = True
    """False when it stopped at a limit, so what it didn't find may still be there."""
    seconds: float = 0.0
    numbers: dict[str, int | float] = Field(default_factory=dict)
    endings: dict[str, Count] = Field(default_factory=dict)
    """Files and lines per ending, the most lines first; only of ``files``."""
    folders: dict[str, Count] = Field(default_factory=dict)
    """The same per folder at the top; ``.`` is the top itself."""


class Report(BaseModel):
    number: int
    commit: str
    started_at: str
    ended_at: str
    parts: list[Part]
    findings: list[Finding]
    """Worst first, at most 500."""
    left_out: dict[Kind, list[str]] = Field(default_factory=dict)
    """The ids of the findings beyond those, per kind."""

    def part(self, name: PartName) -> Part:
        return next(part for part in self.parts if part.name == name)


def in_order(findings: Iterable[Finding]) -> tuple[list[Finding], dict[Kind, list[str]]]:
    """The findings to keep, worst first, and the ids of the others per kind."""
    found = sorted(findings, key=lambda f: (-f.weight, -f.number, f.file or "", f.text, f.id))
    left_out: dict[Kind, list[str]] = {}
    for more in found[MAX_FINDINGS:]:
        left_out.setdefault(more.kind, []).append(more.id)
    return found[:MAX_FINDINGS], left_out

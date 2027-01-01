"""The report of an audit, its parts and its findings."""

import hashlib
from collections.abc import Iterable
from typing import Annotated, Literal, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

PartName = Literal["files", "secrets", "cycles", "install", "lint", "tests", "coverage", "read"]
PARTS: tuple[PartName, ...] = get_args(PartName)
"""In the order they are measured."""
MeasuredKind = Literal[
    "secret", "install", "test", "no_tests", "cycle", "long_file", "maybe_secret", "lint"
]
ReadKind = Literal["security", "layers", "duplicate", "dead_code", "error_handling"]
Kind = MeasuredKind | ReadKind
Severity = Literal["high", "medium", "low"]
KINDS: dict[Kind, PartName] = {
    "secret": "secrets",
    "install": "install",
    "test": "tests",
    "no_tests": "tests",
    "cycle": "cycles",
    "long_file": "files",
    "maybe_secret": "secrets",
    "lint": "lint",
    "security": "read",
    "layers": "read",
    "duplicate": "read",
    "dead_code": "read",
    "error_handling": "read",
}
"""The part that finds each kind."""
ORDER: tuple[tuple[Kind, Severity | None], ...] = (
    ("secret", None),
    ("security", "high"),
    ("install", None),
    ("test", None),
    ("no_tests", None),
    ("security", "medium"),
    ("cycle", None),
    ("error_handling", "high"),
    ("layers", "high"),
    ("duplicate", "high"),
    ("dead_code", "high"),
    ("long_file", None),
    ("error_handling", "medium"),
    ("layers", "medium"),
    ("duplicate", "medium"),
    ("dead_code", "medium"),
    ("maybe_secret", None),
    ("security", "low"),
    ("error_handling", "low"),
    ("layers", "low"),
    ("duplicate", "low"),
    ("dead_code", "low"),
    ("lint", None),
)
"""Every finding there can be, worst first. What an agent read has a severity."""
WEIGHTS = {row: len(ORDER) - at for at, row in enumerate(ORDER)}
MAX_FINDINGS = 500
MAX_FILES = 50
"""The most files of a cycle's group that its finding lists."""
MAX_FOLDERS, MAX_RULES = 20, 10
SUMMARY_MAX, LINE_MAX, PATH_MAX = 800, 250, 200
REDACTED_QUOTE = "[redacted]"


class Place(BaseModel):
    model_config = ConfigDict(frozen=True)

    file: str
    line: int
    quote: str
    """The line as it stands there, or ``[redacted]``."""


class Finding(BaseModel):
    """One thing that is wrong. Its texts are from the repository, so they are untrusted."""

    model_config = ConfigDict(frozen=True)

    id: str
    """The same in every audit for the same fault, wherever in the file it is."""
    kind: Kind
    weight: int
    """Fixed by the kind and the severity; the worst is the largest."""
    number: int
    """How many lines, files or problems; it orders the findings of a kind."""
    file: str | None
    line: int | None
    text: str
    source: Literal["measured", "read"] = "measured"
    """``read``: an agent says so. Code checked only that the place exists."""
    files: tuple[str, ...] = ()
    """A cycle's group, at most 50 of it."""
    cycle: tuple[str, ...] = ()
    """The shortest cycle in the group; the last file imports the first."""
    severity: Severity | None = None
    quote: str | None = None
    places: tuple[Place, ...] = ()
    """Where else a duplicate is."""
    looked_at: bool = True
    """False: an earlier finding of an agent that nobody looked at again."""


def _inside(path: str) -> str:
    """The folder's path from the repository's root; ValueError when it leads out of it."""
    path = path.strip().removeprefix("./").rstrip("/")
    odd = {"", ".", "..", ".git", "~"} & {part.casefold() for part in path.split("/")}
    if path != "." and (odd or "\\" in path or ":" in path or not path.isprintable()):
        raise ValueError("must be a folder in the repository")
    return path


class TargetFolder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: Annotated[str, Field(max_length=PATH_MAX), AfterValidator(_inside)]
    """It may be a new one."""
    what: str = Field(max_length=LINE_MAX)


class Target(BaseModel):
    """The structure to aim for."""

    model_config = ConfigDict(extra="forbid")

    keep: bool
    """The structure that is there works and stays."""
    summary: str = Field(max_length=SUMMARY_MAX)
    folders: list[TargetFolder] = Field(default_factory=list, max_length=MAX_FOLDERS)
    rules: list[Annotated[str, Field(max_length=LINE_MAX)]] = Field(
        default_factory=list, max_length=MAX_RULES
    )
    """Each could be checked, like "pages never import the database"."""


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
    severity: Severity | None = None,
) -> Finding:
    """``rule`` is what tells two findings of a kind in a file apart. It and the file make the id:
    never a line, a number, a severity or a time."""
    key = "\0".join((kind, file or "", rule)).encode("utf-8", "surrogatepass")
    return Finding(
        id=hashlib.sha256(key).hexdigest()[:12],
        kind=kind,
        weight=WEIGHTS[kind, severity],
        severity=severity,
        source="read" if KINDS[kind] == "read" else "measured",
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
    """The ids of the findings beyond those, per kind. Not what the user left out (``Choice``)."""
    target: Target | None = None
    """What the last agent that read the code proposed, or said of the confirmed structure."""
    wish: str | None = None
    """What bothers the user, as it was given for this audit."""

    def part(self, name: PartName) -> Part:
        found = (part for part in self.parts if part.name == name)
        return next(found, Part(name=name, state="not_measured"))  # an older report has fewer


def in_order(findings: Iterable[Finding]) -> tuple[list[Finding], dict[Kind, list[str]]]:
    """The findings to keep, worst first, and the ids of the others per kind. What an agent read
    is always kept: the next audit couldn't find it again."""
    found = sorted(findings, key=lambda f: (-f.weight, -f.number, f.file or "", f.text, f.id))
    room = MAX_FINDINGS - sum(item.source == "read" for item in found)
    kept: list[Finding] = []
    left_out: dict[Kind, list[str]] = {}
    for item in found:
        if item.source == "read" or room > 0:
            kept.append(item)
            room -= item.source == "measured"
        else:
            left_out.setdefault(item.kind, []).append(item.id)
    return kept, left_out

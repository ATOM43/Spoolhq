"""What an agent says of the code, checked against the commit: it describes, code decides.

A finding counts only when its quote stands in its file. Code takes the nearest such line,
makes the id and cleans every text.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from spoolhq.services.audit.look import File, Look
from spoolhq.services.audit.model import (
    LINE_MAX,
    MAX_FOLDERS,
    MAX_RULES,
    REDACTED_QUOTE,
    SUMMARY_MAX,
    Finding,
    Place,
    ReadKind,
    Severity,
    Target,
    TargetFolder,
    finding,
)
from spoolhq.services.audit.text import numbered
from spoolhq.services.gates import FileChange, find_secrets, redact
from spoolhq.services.planner import Unreadable, plain, read_block

MAX_READ, MAX_PLACES = 40, 5
QUOTE_MAX, TEXT_MAX = 200, 400


class _Loose(BaseModel):
    """A key that isn't asked for changes nothing."""

    model_config = ConfigDict(extra="ignore", strict=True)


class _Place(_Loose):
    file: str
    line: int = 1
    quote: str


class _Found(_Place):
    kind: ReadKind
    severity: Severity
    text: str
    places: list[_Place] = Field(default_factory=list)


class _Folder(_Loose):
    path: str
    what: str


class _Target(_Loose):
    keep: bool = True
    summary: str
    folders: list[_Folder] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)


class Earlier(_Loose):
    """What became of an earlier finding; ``line`` and ``quote`` are where it is now."""

    id: str
    state: Literal["fixed", "still_there", "not_looked_at"]
    line: int = 1
    quote: str = ""


class _Answer(_Loose):
    findings: list[Any]
    target: _Target
    earlier: list[Any] = Field(default_factory=list)


@dataclass
class Read:
    """A checked answer."""

    findings: list[Finding]
    dropped: int
    """Findings that named no place that exists, or weren't one."""
    target: Target
    earlier: dict[str, Earlier] = field(default_factory=dict)


@dataclass(frozen=True)
class _Text:
    lines: list[str]
    secret: dict[int, str]
    """Each line that holds a secret, without it."""


class Code:
    """The commit's files, to look a quote up in."""

    def __init__(self, look: Look) -> None:
        self._look = look
        self._files = {file.path: file for file in look.files if file.path.isprintable()}
        self._texts: dict[str, _Text | None] = {}
        self.links = look.links

    def _read(self, file: File) -> _Text | None:
        data = self._look.content(file)
        if data is None:
            return None
        rows = numbered(data)
        lines = [line for _, line in rows]
        cleaned = [line.rstrip("\r") for line in redact("\n".join(lines)).split("\n")]
        secret = {n: clean for (n, line), clean in zip(rows, cleaned, strict=True) if line != clean}
        for hit in find_secrets([FileChange(file.path, None, added=rows)], ()):
            secret[hit.line] = secret.get(hit.line, lines[hit.line - 1]).replace(hit.value, "")
        return _Text(lines, secret)

    def text(self, path: str) -> _Text | None:
        """None when ``path`` is no text file of the commit: also a link, ``..`` and ``/``."""
        if path not in self._texts:
            file = self._files.get(path)
            self._texts[path] = self._read(file) if file else None
        return self._texts[path]

    def place(self, path: str, line: int, quote: str) -> tuple[Place, str] | None:
        """Where ``quote`` stands nearest to ``line``, and what makes its id."""
        path = path.strip().removeprefix("./")
        quote = quote.strip()[:QUOTE_MAX].strip()
        text = self.text(path)
        if text is None or not quote:
            return None
        found = [number for number, row in enumerate(text.lines, 1) if quote in row]
        if not found:
            return None
        number = min(found, key=lambda at: (abs(at - line), at))
        if number in text.secret:
            return Place(file=path, line=number, quote=REDACTED_QUOTE), text.secret[number]
        return Place(file=path, line=number, quote=quote), quote

    def again(self, path: str, line: int, quote: str) -> Place | None:
        """An earlier place as it is now; None when its file is gone. Without its quote it keeps
        the line as far as the file has it."""
        text = self.text(path)
        if text is None:
            return None
        there = [] if quote == REDACTED_QUOTE else [_squash(row) for row in text.lines]
        found = [at for at, row in enumerate(there, 1) if _squash(quote) in row]
        nearest = min(found, key=lambda at: (abs(at - line), at), default=line)
        return Place(file=path, line=min(nearest, len(text.lines)), quote=quote)


def _squash(text: str) -> str:
    return "".join(text.split())


def _shown(place: Place) -> Place:
    """Its quote as one line: a tab can't be seen."""
    return place.model_copy(update={"quote": " ".join(place.quote.split())})


def _finding(raw: Any, code: Code) -> Finding | None:
    try:
        said = _Found.model_validate(raw)
    except ValidationError:
        return None
    found = code.place(said.file, said.line, said.quote)
    text = plain(said.text, TEXT_MAX)
    if found is None or not text:
        return None
    place, key = found
    others = [code.place(other.file, other.line, other.quote) for other in said.places]
    places = dict.fromkeys(_shown(other[0]) for other in others if other and other[0] != place)
    if said.kind == "duplicate" and not places:
        return None
    made = finding(
        said.kind, place.file, _squash(key), text, line=place.line, severity=said.severity
    )
    places = places if said.kind == "duplicate" else {}
    return made.model_copy(
        update={"quote": _shown(place).quote, "places": tuple(places)[:MAX_PLACES]}
    )


def _target(said: _Target, links: set[str]) -> Target:
    folders = []
    for item in said.folders:
        try:
            folder = TargetFolder(path=item.path, what=plain(item.what, LINE_MAX))
        except ValidationError:
            continue
        if not any(f"{folder.path}/".startswith(f"{link}/") for link in links):
            folders.append(folder)
    rules = [line for rule in said.rules if (line := plain(rule, LINE_MAX))]
    return Target(
        keep=said.keep,
        summary=plain(said.summary, SUMMARY_MAX),
        folders=folders[:MAX_FOLDERS],
        rules=rules[:MAX_RULES],
    )


def _earlier(items: Sequence[Any], asked: set[str]) -> dict[str, Earlier]:
    found = {}
    for raw in items:
        try:
            item = Earlier.model_validate(raw)
        except ValidationError:
            continue
        if item.id in asked:
            found[item.id] = item
    return found


def parse_answer(final_text: str, code: Code, earlier: set[str]) -> Read:
    """``earlier`` are the ids that were asked about. Raises Unreadable."""
    try:
        raw = _Answer.model_validate(read_block(final_text, "audit"))
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "the JSON"
        raise Unreadable(f"{where}: {first['msg']}") from None
    target = _target(raw.target, code.links)
    if not target.summary:
        raise Unreadable("target.summary: must not be empty")
    made = [_finding(item, code) for item in raw.findings[:MAX_READ]]
    found = {item.id: item for item in reversed([item for item in made if item])}
    return Read(
        findings=list(found.values()),
        dropped=sum(item is None for item in made),
        target=target,
        earlier=_earlier(raw.earlier, earlier),
    )

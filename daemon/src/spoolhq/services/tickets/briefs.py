"""Briefs: ``features/F01-<slug>.md`` in the plan's folder, what the user wants of one feature in
their own words, and ``bugs/B01-<slug>.md``, the report of a bug (``reports.py``). A plan is made
from a brief, and its tickets name it (``feature``).

A brief is a draft on this machine until its plan is approved. With the plan in the repository
it goes there in the same commit. Briefs may come from a repository, so their text is untrusted.
The format is described in ``docs/ticket-format.md``.
"""

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError, ValidationInfo, field_validator

from spoolhq.core.ids import BRIEF_ID_RE, BRIEF_ID_RULE, BriefKind, brief_kind, slugify
from spoolhq.services.projects import BRIEF_DIRS, Plan, ProjectError, etag_of
from spoolhq.services.projects.errors import PLAN_DIR, format_errors
from spoolhq.services.projects.plan import same_text
from spoolhq.services.projects.yaml_io import dump, to_node, to_plain
from spoolhq.services.tickets import document
from spoolhq.services.tickets.errors import TicketError, TicketValidationError
from spoolhq.services.tickets.model import FILE_ID_CONTEXT
from spoolhq.services.tickets.reports import TEXT_MAX, Report, read_report
from spoolhq.services.tickets.store import InvalidTicket, Ticket

TITLE_MAX = 80
_FOLDERS: dict[BriefKind, str] = dict(zip(("feature", "bug"), BRIEF_DIRS, strict=True))
_PATH_RE = re.compile(r"(?:features/(?P<feature>F\d+)|bugs/(?P<bug>B\d+))-.+\.md")
_FILE_NAME_RULE: dict[BriefKind, str] = {
    "feature": "file name must be <id>-<slug>.md, like F01-loan-reminders.md",
    "bug": "file name must be <id>-<slug>.md, like B01-late-fine.md",
}
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")

FeatureState = Literal["draft", "open", "done"]


class _BriefMeta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    title: str
    created: date

    @field_validator("id")
    @classmethod
    def _id_matches_file(cls, value: str, info: ValidationInfo) -> str:
        if not BRIEF_ID_RE.fullmatch(value):
            raise ValueError(BRIEF_ID_RULE)
        if value != (file_id := (info.context or {}).get(FILE_ID_CONTEXT)):
            raise ValueError(f"{value!r} does not match the file name prefix {file_id!r}")
        return value

    @field_validator("title")
    @classmethod
    def _one_short_line(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        if len(value) > TITLE_MAX or not value.isprintable():
            raise ValueError(f"must be one line of at most {TITLE_MAX} characters")
        return value


@dataclass(frozen=True)
class Brief:
    id: str
    title: str
    created: date
    text: str
    """The markdown below the frontmatter, with ``\\n`` line endings. Of a bug its sections in
    their order, whatever the file's is."""
    file_name: str
    source: bytes
    """The whole file, byte for byte."""
    committed: bool = False
    """It is in the repository's plan."""

    @property
    def kind(self) -> BriefKind:
        return brief_kind(self.id)

    @property
    def report(self) -> Report | None:
        """What a bug's text says; None for a feature."""
        return read_report(self.text) if self.kind == "bug" else None

    @property
    def path(self) -> str:
        """Its path in the plan's folder."""
        return brief_path(self.file_name)

    @property
    def etag(self) -> str:
        return etag_of(self.source)

    @property
    def digest(self) -> str:
        """Of what it says, whatever its line endings: git may change those."""
        return etag_of(self.source.replace(b"\r\n", b"\n")).strip('"')

    @property
    def task(self) -> str:
        """What an agent reads."""
        mark = "Bug: " if self.kind == "bug" else ""
        return f"# {mark}{self.title}\n\n{self.text}"


@dataclass(frozen=True)
class BriefListing:
    briefs: list[Brief]
    """Sorted by number."""
    invalid: list[InvalidTicket]
    """Files that can't be read, each with its errors; they never stop another brief."""


def without_control(text: str) -> str:
    """``text`` for a terminal or a message: only tabs and line breaks are left of the control
    characters."""
    return _CONTROL_RE.sub("\ufffd", text)


def brief_path(file_name: str) -> str:
    """Where a brief whose name holds its id lies in the plan's folder."""
    return f"{_FOLDERS[brief_kind(file_name)]}/{file_name}"


def path_kind(path: str) -> BriefKind:
    """What a file is about, from its folder, also when its name holds no id."""
    return "bug" if path.startswith(f"{_FOLDERS['bug']}/") else "feature"


def _number(feature_id: str) -> int:
    return int(feature_id[1:])


def parse_brief(source: bytes, path: str, *, committed: bool = False) -> Brief:
    """The brief of either kind at ``path`` in the plan's folder. Raises TicketValidationError
    listing every problem."""
    where = f"{PLAN_DIR}/{path}" if committed else path
    file_id, kind = _prefix(path), path_kind(path)
    if file_id is None or not path.isprintable():
        raise TicketValidationError([f"{where!r}: {_FILE_NAME_RULE[kind]}"])
    try:
        text = source.decode("utf-8")
    except UnicodeDecodeError as exc:
        why = f"not UTF-8 text (invalid byte at offset {exc.start})"
        raise TicketValidationError([f"{where}: {why}"]) from exc
    parts = document.split(text, where, untrusted=True)
    if not isinstance(parts.doc, Mapping):
        raise TicketValidationError([f"{where}: the frontmatter must be a mapping of fields"])
    body = parts.body.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    errors: list[str] = []
    meta: _BriefMeta | None = None
    try:
        context = {FILE_ID_CONTEXT: file_id}
        meta = _BriefMeta.model_validate(to_plain(parts.doc), context=context)
    except ValidationError as exc:
        errors += format_errors(exc, _BriefMeta, prefix=where)
    if kind == "bug":
        try:
            body = read_report(body).text
        except TicketValidationError as exc:
            errors += [f"{where}: {error}" for error in exc.errors]
    elif not body.strip():
        errors.append(f"{where}: the text must not be empty")
    elif len(body) > TEXT_MAX:
        errors.append(f"{where}: the text has {len(body):,} characters, at most {TEXT_MAX:,}")
    if errors or meta is None:
        raise TicketValidationError(errors)
    file_name = path.partition("/")[2]
    return Brief(meta.id, meta.title, meta.created, body, file_name, source, committed)


def new_brief(
    feature_id: str, title: str, text: str, created: date, file_name: str | None = None
) -> Brief:
    """A brief as SpoolHQ writes it; a bug's ``text`` is a report (``read_report``). Raises
    TicketValidationError for a title or text that isn't allowed."""
    title = title.strip()
    wrong: list[str] = []
    if brief_kind(feature_id) == "bug":
        try:
            text = read_report(text).text
        except TicketValidationError as exc:
            # A good one in its place, to find out about the title too.
            wrong, text = exc.errors, Report("x", "x").text
    meta = dump(to_node({"id": feature_id, "title": title, "created": created}))
    body = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    source = f"---\n{meta}---\n\n{body}\n".encode("utf-8", "replace")
    path = brief_path(file_name or f"{feature_id}-{slugify(title)}.md")
    try:
        brief = parse_brief(source, path)
    except TicketValidationError as exc:
        raise TicketValidationError([*exc.errors, *wrong]) from exc
    if wrong:
        raise TicketValidationError(wrong)
    return brief


def _files(plan: Plan) -> list[tuple[str, bool]]:
    """Every brief's path in the plan's folder, and whether it is the one in the repository."""
    try:
        committed = plan.committed.brief_paths() if plan.committed is not None else []
    except ProjectError as exc:
        raise TicketError(str(exc)) from exc
    return [(name, True) for name in committed] + [(name, False) for name in plan.brief_paths()]


def _prefix(path: str) -> str | None:
    found = _PATH_RE.fullmatch(path)
    return found["feature"] or found["bug"] if found else None


def brief_id(path: str) -> str | None:
    """The id that a brief's file name holds, also when the file can't be read."""
    found = _prefix(path)
    return found if found and BRIEF_ID_RE.fullmatch(found) else None


def _read(plan: Plan, name: str, committed: bool) -> bytes:
    try:
        if committed and plan.committed is not None:
            return plan.committed.read(name) or b""
        return plan.read_brief(name)
    except (ProjectError, OSError) as exc:
        raise TicketValidationError([str(exc)]) from exc


def briefs_of(plan: Plan) -> BriefListing:
    """Every brief of ``plan``, the features first; ``file_name`` of an invalid one is its path in
    the plan's folder. Of two files with one id none counts, but the one in the
    repository counts against a draft. A draft that says what the one in the repository says is
    left from an approval that stopped early, and is no brief of its own."""
    files = _files(plan)
    briefs: list[Brief] = []
    invalid: list[InvalidTicket] = []
    for name, committed in files:
        same = [n for n, c in files if c == committed and _prefix(n) == _prefix(name) is not None]
        there = [n for n, c in files if c and not committed and _prefix(n) == _prefix(name)]
        try:
            source = _read(plan, name, committed)
            if name in there and same_text(source, _read(plan, name, True)):
                continue
            brief = parse_brief(source, name, committed=committed)
            if len(same) > 1:
                names = [n.partition("/")[2] for n in same]
                raise TicketValidationError([f"more than one file for {brief.id}: {names}"])
            if there:
                again = (
                    "Report yours again as a new bug."
                    if brief.kind == "bug"
                    else "Add yours again as a new feature."
                )
                raise TicketValidationError(
                    [
                        f"{brief.path}: the repository has another {brief.id} by now, "
                        f"{there[0].partition('/')[2]!r}. {again} "
                        "This draft can be discarded"
                    ]
                )
            briefs.append(brief)
        except TicketValidationError as exc:
            # A key of the frontmatter can hold anything, and the errors name it.
            invalid.append(InvalidTicket(name, [without_control(e) for e in exc.errors]))
    return BriefListing(sorted(briefs, key=lambda b: (b.kind == "bug", _number(b.id))), invalid)


def check_same_brief(plan: Plan, brief: Brief) -> None:
    """TicketError when the brief was discarded since it was read. Its number may be another
    feature's by now."""
    if find_brief(plan, brief.id).file_name != brief.file_name:
        raise TicketError(f"{brief.id} was discarded, and is another {brief.kind} now")


def check_briefs(plan: Plan, paths: Collection[str]) -> None:
    """TicketError unless each of these briefs can be read and has its id alone."""
    bad = [f for f in briefs_of(plan).invalid if f.file_name in paths]
    if bad:
        raise TicketError("; ".join(error for file in bad for error in file.errors))


def draft_briefs(plan: Plan, feature_id: str) -> tuple[list[str], bool]:
    """The paths of the draft files with this id, damaged ones too, and whether the repository
    has a brief with it. A file that says what the
    repository's says is no draft, as in ``briefs_of``."""
    files = [(name, committed) for name, committed in _files(plan) if brief_id(name) == feature_id]
    there = [name for name, committed in files if committed]

    def is_left(name: str) -> bool:
        try:
            return name in there and same_text(_read(plan, name, False), _read(plan, name, True))
        except TicketValidationError:
            return False

    drafts = [name for name, committed in files if not committed and not is_left(name)]
    return drafts, bool(there)


def unknown_feature(plan: Plan, feature_id: str) -> str:
    return f"no {brief_kind(feature_id)} {feature_id} in project {plan.run_data.name!r}"


def find_brief(plan: Plan, feature_id: str) -> Brief:
    """TicketError for an unknown feature, and with the reason for one that can't be read."""
    listing = briefs_of(plan)
    for brief in listing.briefs:
        if brief.id == feature_id:
            return brief
    bad = [e for f in listing.invalid if _prefix(f.file_name) == feature_id for e in f.errors]
    raise TicketError("; ".join(bad) or unknown_feature(plan, feature_id))


def brief_text(plan: Plan, feature_id: str | None) -> str | None:
    """The brief for a ticket's agents; None without one, and for one that can't be read: that
    never stops a ticket."""
    if feature_id is None:
        return None
    try:
        return find_brief(plan, feature_id).task
    except (TicketError, ProjectError):
        return None


def next_brief_id(plan: Plan, tickets: Iterable[Ticket], kind: BriefKind = "feature") -> str:
    """One above the highest number that a brief of this kind or a ticket has; a damaged file
    counts too."""
    taken = [found for name, _ in _files(plan) if (found := _prefix(name))]
    taken += [ticket.meta.feature for ticket in tickets if ticket.meta.feature]
    letter = "B" if kind == "bug" else "F"
    numbers = [_number(brief) for brief in taken if brief.startswith(letter)]
    return f"{letter}{max(numbers, default=0) + 1:02d}"


def feature_state(feature_id: str, tickets: Iterable[Ticket]) -> FeatureState:
    """``draft`` until one of its tickets is approved, ``done`` when all are done."""
    statuses = {t.meta.status for t in tickets if t.meta.feature == feature_id}
    if not statuses - {"draft"}:
        return "draft"
    return "done" if statuses == {"done"} else "open"


def drop_brief_drafts(plan: Plan) -> None:
    """Remove the drafts that say what the repository's briefs say."""
    committed = set(plan.committed.brief_paths()) if plan.committed is not None else set()
    for name in committed.intersection(plan.brief_paths()):
        if same_text(plan.read_brief(name), _read(plan, name, True)):
            (plan.run_data / name).unlink(missing_ok=True)

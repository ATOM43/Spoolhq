"""Reading and saving the tickets of a project: ``<workspace>/tickets/<id>-<slug>.md``."""

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from spoolhq.core.ids import check_ticket_id
from spoolhq.services.projects import (
    Plan,
    ProjectError,
    etag_of,
    plan_in,
    run_data_dir,
)
from spoolhq.services.projects.errors import format_errors
from spoolhq.services.projects.yaml_io import to_plain, write_atomic
from spoolhq.services.tickets import document
from spoolhq.services.tickets.checklist import parse_done_when
from spoolhq.services.tickets.document import TicketText
from spoolhq.services.tickets.done import check_done, with_done
from spoolhq.services.tickets.errors import (
    TICKETS_DIR,
    TicketError,
    TicketValidationError,
    source_name,
)
from spoolhq.services.tickets.model import (
    FILE_ID_CONTEXT,
    TICKET_STATUSES,
    DoneItem,
    TicketMeta,
)
from spoolhq.services.tickets.state import STATE_FILE, TicketState, read_states, write_states

FILE_NAME_RE = re.compile(r"(?P<prefix>[^-]+)-(?P<slug>.+)\.md")
FILE_NAME_RULE = "file name must be <id>-<slug>.md, like T04-project-workspace.md"
LOCAL_FIELDS = ("status", "tracker_ref")
NOT_COMPARED = (*LOCAL_FIELDS, "unanchored_criteria")
"""What may differ between an approved ticket and the draft it was: the flag is worked out
again at the approval."""
NOT_SHARED = "belongs only on this machine, not in the repository"
ONLY_DRAFTS = "must be draft: approved tickets are in the repository's .spoolhq/tickets/"


@dataclass
class Ticket:
    """One ticket file: validated frontmatter plus the body as the exact original text.

    Change ``meta`` (assignments are validated) or ``body`` and pass the ticket to
    ``save_ticket``; only the frontmatter keys that changed are rewritten.
    """

    meta: TicketMeta
    body: str
    file_name: str
    _text: TicketText = field(repr=False, compare=False)
    _loaded: dict[str, Any] = field(repr=False, compare=False)
    """The frontmatter values as loaded, to tell which keys changed."""
    approved: bool = False
    """The file is in the repository's plan, so only the status and the tracker's reference
    can be saved, on this machine."""

    @property
    def id(self) -> str:
        return self.meta.id

    @property
    def text(self) -> str:
        """The body with ``\n`` line endings: parse this, never ``body``, so a CRLF file
        reads the same; ``body`` stays byte for byte for saving."""
        return self.body.replace("\r\n", "\n").replace("\r", "\n")

    @property
    def source(self) -> str:
        """The whole file as it was read or last saved, byte for byte."""
        return self._text.join()

    @property
    def done_when(self) -> list[DoneItem]:
        """The checklist under ``## Done when``; empty if the section is missing."""
        return parse_done_when(self.text)[0]

    @property
    def warnings(self) -> list[str]:
        """Problems that do not make the ticket invalid, such as a missing Done-when."""
        source = source_name(self.file_name, approved=self.approved)
        return [f"{source}: {w}" for w in parse_done_when(self.text)[1]]


@dataclass(frozen=True)
class InvalidTicket:
    """A ticket file that failed to load, with every problem found."""

    file_name: str
    errors: list[str]


@dataclass(frozen=True)
class TicketListing:
    tickets: list[Ticket]
    """Valid tickets matching the filters, sorted by id."""
    invalid: list[InvalidTicket]
    """Files that failed to load (not filtered), sorted by file name."""


def _id_sort_key(ticket_id: str) -> tuple[int, str]:
    return int(ticket_id[1:]), ticket_id


def parse_ticket(text: str, file_name: str, state: TicketState | None = None) -> Ticket:
    """Parse the text of a ticket file; raises TicketValidationError listing every problem.
    ``state`` is what an approved ticket's file in the repository must leave out."""
    approved = state is not None
    source = source_name(file_name, approved=approved)
    errors = []
    name = FILE_NAME_RE.fullmatch(file_name)
    if name is None:
        errors.append(f"{source}: {FILE_NAME_RULE}")
    try:
        parts = document.split(text, source, untrusted=approved)
    except TicketValidationError as exc:
        raise TicketValidationError(errors + exc.errors) from exc
    data = parts.doc
    meta: TicketMeta | None = None
    if data is None:
        errors.append(f"{source}: the frontmatter is empty")
    elif not isinstance(data, Mapping):
        errors.append(f"{source}: the frontmatter must be a mapping of fields")
    else:
        context = {FILE_ID_CONTEXT: name["prefix"]} if name else None
        values = to_plain(data)
        if state is not None:
            errors += [f"{source}: {key}: {NOT_SHARED}" for key in LOCAL_FIELDS if key in values]
            values |= state.model_dump()
        try:
            meta = TicketMeta.model_validate(values, context=context)
        except ValidationError as exc:
            errors.extend(format_errors(exc, TicketMeta, prefix=source))
    if errors or meta is None:
        raise TicketValidationError(errors)
    return Ticket(
        meta=meta,
        body=parts.body,
        file_name=file_name,
        _text=parts,
        _loaded=meta.model_dump(),
        approved=approved,
    )


@dataclass(frozen=True)
class TicketSource:
    """A ticket file's bytes, not parsed yet, so an invalid one has an ETag too."""

    file_name: str
    data: bytes
    state: TicketState | None = None
    """Of an approved ticket in the repository."""

    @property
    def etag(self) -> str:
        state = b"" if self.state is None else b"\0" + self.state.model_dump_json().encode()
        return etag_of(self.data + state)

    def parse(self) -> Ticket:
        """Raises TicketValidationError listing every problem."""
        source = source_name(self.file_name, approved=self.state is not None)
        try:
            text = self.data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise TicketValidationError(
                [f"{source}: not UTF-8 text (invalid byte at offset {exc.start})"]
            ) from exc
        return parse_ticket(text, self.file_name, self.state)


def _source(file_name: str, path: Path, read: Callable[[], bytes]) -> TicketSource:
    """What ``read`` gives; TicketError naming ``path`` when it can't be read."""
    try:
        return TicketSource(file_name, read())
    except FileNotFoundError as exc:
        raise TicketError(f"{source_name(file_name)}: not found at {path}") from exc
    except OSError as exc:
        raise TicketError(f"{source_name(file_name)}: cannot read {path}: {exc}") from exc


def read_ticket(path: Path) -> Ticket:
    """Load one ticket file; raises TicketValidationError listing every problem."""
    return _source(path.name, path, path.read_bytes).parse()


def render_ticket(ticket: Ticket) -> str:
    """The ticket file's new text: changed frontmatter keys rewritten, the body as is."""
    current = ticket.meta.model_dump()
    changes = {key: value for key, value in current.items() if ticket._loaded.get(key) != value}
    frontmatter = document.update_frontmatter(ticket._text, changes)
    return ticket._text.join(frontmatter=frontmatter, body=ticket.body)


def render_approved(ticket: Ticket) -> str:
    """The file of a draft as it goes into the repository: what is only this machine's is left
    out."""
    current = ticket.meta.model_dump()
    changes = {key: value for key, value in current.items() if ticket._loaded.get(key) != value}
    frontmatter = document.update_frontmatter(ticket._text, changes, LOCAL_FIELDS)
    return ticket._text.join(frontmatter=frontmatter, body=ticket.body)


def render_on_machine(ticket: Ticket) -> str:
    """The file of an approved ticket in the repository as it is when the plan is on this
    machine: what only this machine knows is where SpoolHQ writes it in a new ticket."""
    values = {key: getattr(ticket.meta, key) for key in LOCAL_FIELDS}
    known = {key: value for key, value in values.items() if value is not None}
    before = ("id", "title", "phase", "depends_on")
    frontmatter = document.update_frontmatter(ticket._text, known, after={"status": before})
    return ticket._text.join(frontmatter=frontmatter)


def project_run_data(project: str, *, projects_dir: Path) -> Path:
    """The project's run data, whose locks every ticket change takes; the project must
    exist."""
    try:
        folder = run_data_dir(project, projects_dir)
    except ProjectError as exc:
        raise TicketError(str(exc)) from exc
    if not folder.is_dir():
        raise TicketError(f"no project {project!r} in {projects_dir}")
    return folder


def tickets_dir(project: str, *, projects_dir: Path) -> Path:
    """``<projects_dir>/<project>/tickets``; the project folder must exist."""
    return project_run_data(project, projects_dir=projects_dir) / TICKETS_DIR


@dataclass(frozen=True)
class _TicketFile:
    """One ticket file of a plan: in the workspace, or approved and in the repository."""

    plan: Plan
    name: str
    approved: bool = False

    @property
    def path(self) -> Path:
        """Where the file is in the workspace, unless it is ``approved``."""
        return self.plan.run_data / TICKETS_DIR / self.name

    @property
    def source_name(self) -> str:
        return source_name(self.name, approved=self.approved)

    @property
    def id(self) -> str | None:
        match = FILE_NAME_RE.fullmatch(self.name)
        return match["prefix"] if match else None

    def read(self, states: Mapping[str, TicketState]) -> TicketSource:
        """The file's bytes; ``states`` has the approved tickets' states."""
        if not self.approved or self.plan.committed is None:
            return _source(self.name, self.path, partial(self.plan.read_ticket, self.name))
        try:
            data = self.plan.committed.read(approved_path(self.name))
        except ProjectError as exc:
            raise TicketError(str(exc)) from exc
        return TicketSource(self.name, data or b"", states.get(self.id or "", TicketState()))

    def load(self, states: Mapping[str, TicketState]) -> Ticket:
        ticket = self.read(states).parse()
        if self.plan.in_repository and not self.approved and ticket.meta.status != "draft":
            raise TicketValidationError([f"{self.source_name}: status: {ONLY_DRAFTS}"])
        return ticket


def _ticket_files(plan: Plan) -> tuple[list[_TicketFile], dict[str, TicketState]]:
    """Every ticket file of the plan, and the states of the approved ones. TicketError when
    the plan in the repository or the states can't be read."""
    files = [_TicketFile(plan, name) for name in plan.ticket_names()]
    try:
        committed = plan.committed
        if committed is None:
            return files, {}
        if problems := committed.problems():
            raise TicketError("\n".join(problems))
    except ProjectError as exc:
        raise TicketError(str(exc)) from exc
    left = _leftovers(plan)
    return (
        _approved_files(plan) + [file for file in files if file.name not in left],
        with_done(plan, read_states(plan.run_data)),
    )


def _approved_files(plan: Plan) -> list[_TicketFile]:
    names = plan.committed.ticket_names() if plan.committed is not None else []
    return [_TicketFile(plan, name, approved=True) for name in names]


def _leftovers(plan: Plan) -> dict[str, str]:
    """The drafts that say what an approved ticket says (file name → id): an approval stopped
    before it removed them. They are no tickets of their own."""
    approved = {file.id: file for file in _approved_files(plan) if file.id}
    found = {}
    for draft in (_TicketFile(plan, name) for name in plan.ticket_names()):
        if draft.id is None or draft.id not in approved:
            continue
        try:
            texts = [f.read({}).data.decode("utf-8") for f in (draft, approved[draft.id])]
        except (TicketError, UnicodeDecodeError):
            continue
        if document.same_but(texts[0], texts[1], NOT_COMPARED):
            found[draft.name] = draft.id
    return found


def drop_leftovers(run_data: Path) -> list[str]:
    """Remove the drafts that are approved by now; their ids. Hold ``ticket_files_lock``, or
    the project's edit lock while an approved ticket changes."""
    plan = plan_in(run_data)
    left = _leftovers(plan)
    for name in left:
        (run_data / TICKETS_DIR / name).unlink(missing_ok=True)
    return sorted(left.values(), key=_id_sort_key)


def approved_path(file_name: str) -> str:
    """The path in ``.spoolhq/`` of an approved ticket."""
    return f"{TICKETS_DIR}/{file_name}"


def check_approved(plan: Plan, file_names: Collection[str]) -> None:
    """TicketError unless each of these approved tickets can be read and its id is its own."""
    files = _approved_files(plan)
    for file in (file for file in files if file.name in file_names):
        ticket_id = file.load({}).id
        same = [other for other in files if other.id == ticket_id]
        if len(same) > 1:
            raise TicketError(_same_id(ticket_id, same))


def _find(
    project: str, ticket_id: str, *, projects_dir: Path
) -> tuple[_TicketFile, dict[str, TicketState]]:
    try:
        check_ticket_id(ticket_id)
    except ValueError as exc:
        raise TicketError(str(exc)) from None
    files, states = _ticket_files(plan_in(project_run_data(project, projects_dir=projects_dir)))
    matches = [file for file in files if file.id == ticket_id]
    if not matches:
        raise TicketError(f"no ticket {ticket_id} in project {project!r}")
    if len(matches) > 1:
        raise TicketError(_same_id(ticket_id, matches))
    return matches[0], states


def _same_id(ticket_id: str, files: Sequence[_TicketFile]) -> str:
    names = ", ".join(file.source_name for file in files)
    return f"more than one file for {ticket_id}: {names}"


def find_ticket_file(project: str, ticket_id: str, *, projects_dir: Path) -> Path | None:
    """The file to change for ``ticket_id`` (by file-name prefix, so an invalid file is found
    too); None for an approved ticket in the repository."""
    file, _ = _find(project, ticket_id, projects_dir=projects_dir)
    return None if file.approved else file.path


def ticket_source(project: str, ticket_id: str, *, projects_dir: Path) -> TicketSource:
    """The file for ``ticket_id``, valid or not."""
    file, states = _find(project, ticket_id, projects_dir=projects_dir)
    return file.read(states)


def list_tickets(
    project: str,
    *,
    projects_dir: Path,
    status: str | None = None,
    phase: int | None = None,
) -> TicketListing:
    """Every ticket of ``project``, sorted by id, optionally filtered by status and phase."""
    if status is not None and status not in TICKET_STATUSES:
        expected = ", ".join(TICKET_STATUSES)
        raise TicketError(f"unknown status {status!r}; expected one of: {expected}")
    found = tickets_of(plan_in(project_run_data(project, projects_dir=projects_dir)))
    tickets = [
        ticket
        for ticket in found.tickets
        if status in (None, ticket.meta.status) and phase in (None, ticket.meta.phase)
    ]
    return TicketListing(tickets=tickets, invalid=found.invalid)


def tickets_of(plan: Plan) -> TicketListing:
    """Every ticket of ``plan``. An invalid file never stops the others from loading; it is
    returned in ``invalid`` with its errors. So is an id that is both a draft and approved."""
    tickets: list[Ticket] = []
    invalid: list[InvalidTicket] = []
    files, states = _ticket_files(plan)
    approved = {file.id: file for file in files if file.approved and file.id}
    both = {file.id: file for file in files if not file.approved and file.id in approved}
    for file in files:
        if file.id in both:
            if not file.approved:
                same = _same_id(file.id or "", [approved[file.id], file])
                invalid.append(InvalidTicket(file.name, [same]))
            continue
        try:
            ticket = file.load(states)
        except TicketValidationError as exc:
            invalid.append(InvalidTicket(file.name, exc.errors))
            continue
        except TicketError as exc:
            invalid.append(InvalidTicket(file.name, [str(exc)]))
            continue
        tickets.append(ticket)
    tickets.sort(key=lambda ticket: _id_sort_key(ticket.id))
    invalid.sort(key=lambda entry: entry.file_name)
    return TicketListing(tickets=tickets, invalid=invalid)


def load_ticket(project: str, ticket_id: str, *, projects_dir: Path) -> Ticket:
    """Load the ticket ``ticket_id``; raises TicketValidationError if its file is invalid."""
    file, states = _find(project, ticket_id, projects_dir=projects_dir)
    return file.load(states)


def is_changed(ticket: Ticket) -> bool:
    """Whether more than the status and the tracker's reference differs from the file."""
    now = ticket.meta.model_dump()
    changed = {key for key, value in now.items() if ticket._loaded.get(key) != value}
    return bool(changed - {*LOCAL_FIELDS}) or ticket.body != ticket._text.body


def check_stays_approved(ticket: Ticket, status: str) -> None:
    """A ticket in the repository is approved for everyone, so it can't become a draft."""
    if ticket.approved and status == "draft":
        raise TicketError(f"{ticket.id} is approved and in the repository; edit it instead")


def _save_approved(run_data: Path, ticket: Ticket) -> Path:
    """Save the status and the tracker's reference on this machine. ``done`` is only taken of a
    ticket that is, and then not written: its status goes from the file."""
    check_stays_approved(ticket, ticket.meta.status)
    if is_changed(ticket):
        raise TicketError(f"{ticket.id} is in the repository; its text changes with a commit")
    if ticket.meta.status == "done":
        check_done(plan_in(run_data), ticket.id)
    state = TicketState.model_validate(ticket.meta.model_dump(include={*LOCAL_FIELDS}))
    write_states(run_data, {ticket.id: state})
    ticket._loaded = ticket.meta.model_dump()
    return run_data / STATE_FILE


def save_ticket(project: str, ticket: Ticket, *, projects_dir: Path) -> Path:
    """Write ``ticket`` back to its file, atomically.

    Only frontmatter keys whose value changed are rewritten; comments, key order,
    quoting, line endings and the body's exact text are kept. Saving an unchanged
    ticket writes the same bytes it was read from.

    Of an approved ticket in the repository only a new status or tracker reference is saved,
    in the state file (``commit_ticket`` changes the rest). Hold ``ticket_files_lock``. A draft
    can't become approved here.
    """
    run_data = project_run_data(project, projects_dir=projects_dir)
    if ticket.approved:
        return _save_approved(run_data, ticket)
    if ticket.meta.status != "draft" and plan_in(run_data).in_repository:
        raise TicketError(f"{ticket.id} is a draft; approving the plan makes it ready")
    path = tickets_dir(project, projects_dir=projects_dir) / ticket.file_name
    if not path.parent.is_dir():
        raise TicketError(f"no tickets folder in project {project!r}: {path.parent}")
    source = source_name(ticket.file_name)
    name = FILE_NAME_RE.fullmatch(ticket.file_name)
    context = {FILE_ID_CONTEXT: name["prefix"]} if name else None
    # model_copy(update=...) skips validation, so check the values before writing them.
    try:
        TicketMeta.model_validate(ticket.meta.model_dump(), context=context)
    except ValidationError as exc:
        raise TicketValidationError(format_errors(exc, TicketMeta, prefix=source)) from exc

    text = render_ticket(ticket)
    write_atomic(path, text)
    saved = parse_ticket(text, ticket.file_name)
    ticket._text, ticket._loaded = saved._text, saved._loaded
    return path

"""Draft ticket files, the hashes that tell which drafts the user edited, and what stops a
draft plan from being approved (``approval.py`` approves it).

``<workspace>/.spoolhq/plan.json`` records the SHA-256 of every draft the planner wrote.
On a re-plan a draft whose file still has that hash is the planner's to replace; every
other ticket (edited or hand-made drafts, anything not in ``draft``) is kept byte for
byte. That is decided when the plan is written, not when planning started. Writes are
all-or-nothing: every file is staged next to its target first, and an
error while swapping them in puts the old files back.
"""

import hashlib
import json
import logging
import re
import threading
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from spoolhq.core.ids import TICKET_ID_RE, id_key, slugify
from spoolhq.services.notes import ROOT, NotesHome
from spoolhq.services.planner.checks import GATE, check_problems, marker
from spoolhq.services.planner.criteria import NO_INTERFACE, unanchored
from spoolhq.services.planner.model import PlannedTicket, PlannerError, PlanNotes
from spoolhq.services.planner.setup import setup_problems
from spoolhq.services.planner.ui_present import UiWork
from spoolhq.services.projects import Project, plan_in, run_data_dir
from spoolhq.services.projects.yaml_io import dump, to_node
from spoolhq.services.scheduler import (
    PlanProblem,
    SchedulerError,
    ticket_files_lock,
    used_ids,
    validate_plan,
)
from spoolhq.services.stack import (
    Choice,
    PlannedStack,
    planned_stack,
    read_choice,
    read_setup,
    still_fits,
)
from spoolhq.services.tickets import (
    Brief,
    InvalidTicket,
    Ticket,
    TicketError,
    TicketListing,
    find_brief,
    list_tickets,
    project_run_data,
    replace_all,
    ticket_path,
)
from spoolhq.services.tickets.store import FILE_NAME_RE

logger = logging.getLogger(__name__)

PLAN_FILE = ".spoolhq/plan.json"
UNMATCHED = "unmatched_deletions"
"""In ``plan.json``: ticket id → its ``allow_deletions`` that matched no file."""
TEMPLATE_FILES = "template_files"
"""In ``plan.json``: path → size of each file that only the chosen template brings."""
WARNINGS = "warnings"
"""In ``plan.json``: the ``PlanNote``s that stayed."""
NOT_BUILT = "not_built"
"""In ``plan.json``: the ``NotBuilt`` parts of the task."""
UNDERSTOOD = "understood"
"""In ``plan.json``: the ``Understood`` entries, empty when none was usable. They stay there
after approval."""
FEATURE = "feature"
"""In ``plan.json``: the ``id`` of the feature the plan is for and the ``brief``'s digest."""
EXPECTED_LINES = "expected_lines"
"""In ``plan.json``: ticket id → the changed lines the planner expects."""
STACK_CHANGED = (
    "The repository or project.yaml changed since the plan was made. Generate the plan again"
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def source_hash(ticket: Ticket) -> str:
    """The hash of the file ``ticket`` was read from."""
    return sha256(ticket.source.encode("utf-8"))


def done_when_items(
    planned: PlannedTicket, test_command: str
) -> tuple[tuple[str, str | None], ...]:
    """The ticket's ``(text, check)`` items, ending with `` `<test command>` passes``
    (added if missing), which the test gate checks unless the planner said otherwise."""
    last = f"`{test_command}` passes"
    items = tuple((item.text, item.check) for item in planned.done_when)
    check = None
    if items[-1][0] == last:
        items, check = items[:-1], items[-1][1]
    return (*items, (last, check or f"{GATE}test"))


def draft_file_name(planned: PlannedTicket) -> str:
    return f"{planned.id}-{slugify(planned.title)}.md"


def render_draft(planned: PlannedTicket, test_command: str, feature: str | None = None) -> str:
    """The text of a ``draft`` ticket file that round-trips through the tickets store.
    ``needs_examples`` is always written, empty when the planner gave none: its presence
    marks the ticket as generated, so ``unanchored_criteria`` applies to it. ``feature`` is the
    one it is planned for."""
    estimate = planned.estimate_h
    frontmatter = {
        "id": planned.id,
        "title": planned.title,
        "phase": planned.phase,
        "depends_on": list(planned.depends_on),
        "status": "draft",
        "estimate_h": int(estimate) if estimate.is_integer() else estimate,
        "review_required": planned.review_required,
    }
    if feature is not None:
        frontmatter["feature"] = feature
    if planned.allow_deletions:
        frontmatter["allow_deletions"] = list(planned.allow_deletions)
    frontmatter["needs_examples"] = planned.needs_examples or ""
    items = done_when_items(planned, test_command)
    if unanchored([text for text, _ in items], planned.needs_examples):
        frontmatter["unanchored_criteria"] = True
    if planned.inputs:
        frontmatter["inputs"] = list(planned.inputs)
    if planned.screens:
        frontmatter["screens"] = list(planned.screens)
    if planned.ui_shell:
        frontmatter["ui_shell"] = True
    lines = ["## Purpose", planned.purpose, "", "## Scope"]
    lines += [f"- {item}" for item in planned.scope]
    if planned.interface is not None:
        lines += ["", "## Interface"]
        lines += [f"- {item}" for item in planned.interface or (NO_INTERFACE,)]
    lines += ["", "## Done when"]
    # A missing check is written empty, so the file shows it as one to fix.
    lines += [f"- [ ] {text}{marker(check or '')}" for text, check in items]
    return f"---\n{dump(to_node(frontmatter))}---\n\n" + "\n".join(lines) + "\n"


# --- what a re-plan may replace ---------------------------------------------------------


@dataclass(frozen=True)
class Existing:
    """A project's tickets, split into those kept as they are and those a plan replaces."""

    kept: tuple[Ticket, ...]
    replaceable: tuple[Ticket, ...]
    """Drafts the planner wrote and nobody edited since."""


def recorded_hashes(workspace: Path) -> dict[str, str]:
    """The hashes in ``plan.json``; a missing or unreadable file records nothing."""
    try:
        data = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
        tickets = data["tickets"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if not isinstance(tickets, dict):
        return {}
    return {key: value for key, value in tickets.items() if isinstance(value, str)}


def recorded_feature(workspace: Path) -> tuple[str, str] | None:
    """The feature that the plan in ``plan.json`` is for, and its brief's digest."""
    try:
        found = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))[FEATURE]
        return str(found["id"]), str(found["brief"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _split(
    project: str, listing: TicketListing, projects_dir: Path, feature: str | None
) -> Existing:
    """Raises PlannerError while the drafts of another plan wait: one waits at a time. Drafts
    that no planner wrote don't count."""
    recorded = recorded_hashes(run_data_dir(project, projects_dir))
    others = {
        ticket.meta.feature or ""
        for ticket in listing.tickets
        if ticket.meta.status == "draft"
        and (ticket.meta.feature or ticket.id in recorded)
        and ticket.meta.feature != feature
    }
    if others:
        whose = min(others) or "the plan"
        raise PlannerError(f"Approve or discard the drafts of {whose} first")
    kept: list[Ticket] = []
    replaceable: list[Ticket] = []
    for ticket in listing.tickets:
        if ticket.meta.status == "draft" and recorded.get(ticket.id) == source_hash(ticket):
            replaceable.append(ticket)
        else:
            kept.append(ticket)
    return Existing(tuple(kept), tuple(replaceable))


def load_existing(project: str, *, projects_dir: Path, feature: str | None = None) -> Existing:
    """Split the project's tickets for a plan of ``feature``, or of the whole product; raises
    PlannerError if any ticket file is invalid, or while another plan waits."""
    try:
        with ticket_files_lock(project_run_data(project, projects_dir=projects_dir)):
            listing = list_tickets(project, projects_dir=projects_dir)
            existing = _split(project, listing, projects_dir, feature)
    except (TicketError, SchedulerError, OSError) as exc:
        raise PlannerError(str(exc)) from exc
    if listing.invalid:
        problems = [error for ticket in listing.invalid for error in ticket.errors]
        raise PlannerError(
            "some ticket files are invalid; fix them first (spool plan check): "
            + "; ".join(problems)
        )
    return existing


# --- writing ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Written:
    """What ``write_plan`` did."""

    ids: tuple[str, ...]
    deleted: tuple[str, ...]
    """The unedited drafts the new plan dropped."""
    kept: tuple[str, ...]
    renamed: Mapping[str, str]
    """The planner's id → the ticket's, for each number taken while planning."""


def rename_ids(text: str, renamed: Mapping[str, str]) -> str:
    """``text`` with every id of ``renamed`` that stands as a whole word replaced, all in one
    pass: ``T14`` changes in "after T14", never in ``T140`` or ``T14x``."""
    if not renamed:
        return text
    ids = "|".join(map(re.escape, renamed))
    return re.sub(rf"\b(?:{ids})\b", lambda match: renamed[match[0]], text)


def _renamed(new: Collection[str], taken: Collection[str], used: Collection[str]) -> dict[str, str]:
    """The next free id for each of ``new`` that is ``taken``. ``used`` ids are skipped too."""
    known = [i for i in (*new, *taken, *used) if TICKET_ID_RE.fullmatch(i)]
    highest = max((id_key(i)[0] for i in known), default=0)
    clashes = sorted(set(new) & set(taken), key=id_key)
    return {old: f"T{highest + n:02d}" for n, old in enumerate(clashes, 1)}


def write_plan(
    project: str,
    drafts: Mapping[str, str],
    *,
    projects_dir: Path,
    cancel: threading.Event | None = None,
    now: datetime | None = None,
    choice: Choice | None = None,
    setup: str | None = None,
    ui_spec: bool = False,
    ui_work: UiWork | None = None,
    unmatched: Mapping[str, Sequence[str]] | None = None,
    template_files: Mapping[str, int] | None = None,
    notes: PlanNotes | None = None,
    brief: Brief | None = None,
) -> Written | None:
    """Write ``drafts`` (file name → text) against the tickets there are now, read again under
    ``ticket_files_lock``: the drafts the planner wrote and nobody edited since are replaced,
    everything else is kept, and a new ticket whose number was taken gets the next free one.
    The new hashes go to ``plan.json``, with the stack the plan waits for (``choice``) and
    the ticket that sets a new one up (``setup``), and that the plan has a UI spec
    (``ui_spec``; ``ui_work`` is a feature's part of it), and each ticket's
    ``allow_deletions`` that matched no file (``unmatched``),
    the files that only the template brings (``template_files``, with their sizes), and what the
    comparison with the task found (``notes``). ``brief`` is the feature's that the plan is
    for, as the planner read it.
    None, with nothing changed, if ``cancel`` is set."""
    workspace = run_data_dir(project, projects_dir)
    try:
        used = used_ids(project, workspace, projects_dir=projects_dir)  # runs git, so before
        with ticket_files_lock(workspace):
            if cancel is not None and cancel.is_set():
                return None
            at = now or datetime.now(UTC)
            files = {UNMATCHED: unmatched or {}, TEMPLATE_FILES: template_files or {}}
            notes = notes or PlanNotes()
            ui = _ui_record(ui_work) if ui_spec else None
            return _write_plan(
                project, drafts, used, projects_dir, at, choice, setup, ui, files, notes, brief
            )
    except (OSError, TicketError, SchedulerError) as exc:
        raise PlannerError(f"cannot write the plan; nothing changed: {exc}") from exc


def _ui_record(work: UiWork | None) -> dict[str, Any]:
    return {"feature": work.record()} if work else {}


def _notes_record(notes: PlanNotes, renamed: Mapping[str, str]) -> dict[str, object]:
    """``notes`` for ``plan.json``, with the tickets' final ids; the task's words stay."""
    record: dict[str, object] = {}
    if notes.warnings:
        record[WARNINGS] = [
            {
                "code": note.code,
                "ticket": renamed.get(note.ticket, note.ticket) if note.ticket else None,
                "message": rename_ids(note.message, renamed),
                "text": note.text,
            }
            for note in notes.warnings
        ]
    if notes.not_built:
        record[NOT_BUILT] = [
            asdict(part) | {"note": rename_ids(part.note, renamed)} for part in notes.not_built
        ]
    if notes.expected_lines:
        record[EXPECTED_LINES] = {renamed.get(i, i): n for i, n in notes.expected_lines.items()}
    if notes.understood or notes.misread:
        record[UNDERSTOOD] = [
            asdict(entry) | {"text": rename_ids(entry.text, renamed)} for entry in notes.understood
        ]
    return record


def _write_plan(
    project: str,
    drafts: Mapping[str, str],
    used: Collection[str],
    projects_dir: Path,
    now: datetime,
    choice: Choice | None,
    setup: str | None,
    ui_spec: dict[str, Any] | None,
    globs_and_files: Mapping[str, Mapping[str, Any]],
    notes: PlanNotes,
    brief: Brief | None,
) -> Written:
    workspace = run_data_dir(project, projects_dir)
    place = partial(ticket_path, project, projects_dir=projects_dir)
    listing = list_tickets(project, projects_dir=projects_dir)
    existing = _split(project, listing, projects_dir, brief.id if brief else None)
    if brief is not None:
        # It may have been discarded meanwhile, and its number may be another feature's by now.
        if find_brief(plan_in(workspace), brief.id).file_name != brief.file_name:
            raise TicketError(f"{brief.id} was discarded, and is another feature now")
    # An invalid file is the user's, and its number is as taken as a valid one's.
    broken = [m["prefix"] for t in listing.invalid if (m := FILE_NAME_RE.fullmatch(t.file_name))]
    new = [name.split("-", 1)[0] for name in drafts]
    # An approved setup ticket's id keeps its rules, so no new ticket gets it.
    approved = read_setup(workspace)
    taken = [*(ticket.id for ticket in existing.kept), *broken]
    taken += [approved.ticket] if approved else []
    renamed = _renamed(new, taken, [*used, *(ticket.id for ticket in existing.replaceable)])
    files: dict[str, str] = {}
    for name, text in drafts.items():
        ticket_id, _, rest = name.partition("-")
        files[f"{renamed.get(ticket_id, ticket_id)}-{rest}"] = rename_ids(text, renamed)
    ids = {name.split("-", 1)[0]: name for name in files}
    gone = [ticket for ticket in existing.replaceable if ticket.file_name not in files]
    record: dict[str, object] = {
        "generated_at": now.isoformat(timespec="seconds"),
        "tickets": {
            ticket_id: sha256(files[ids[ticket_id]].encode("utf-8"))
            for ticket_id in sorted(ids, key=id_key)
        },
    }
    if brief is not None:
        record[FEATURE] = {"id": brief.id, "brief": brief.digest}
    if choice is not None and choice.stack is None:
        record["template"] = choice.template
    elif choice is not None and choice.stack is not None and setup is not None:
        record["stack"] = choice.stack.model_dump(mode="json")
        record["setup"] = renamed.get(setup, setup)
    if ui_spec is not None:  # a ticket that is done by now builds none of its screens
        done = [ticket.id for ticket in existing.kept if ticket.meta.status == "done"]
        record["ui_spec"] = {"done": done, **ui_spec}
    if unmatched := globs_and_files[UNMATCHED]:
        record[UNMATCHED] = {renamed.get(i, i): list(globs) for i, globs in unmatched.items()}
    if globs_and_files[TEMPLATE_FILES]:
        record[TEMPLATE_FILES] = dict(globs_and_files[TEMPLATE_FILES])
    record |= _notes_record(notes, renamed)
    writes = {place(name): text for name, text in files.items()}
    writes[workspace / PLAN_FILE] = json.dumps(record, indent=2) + "\n"
    replace_all(writes, [place(ticket.file_name) for ticket in gone])
    return Written(
        ids=tuple(sorted(ids, key=id_key)),
        deleted=tuple(ticket.id for ticket in gone if ticket.id not in ids),
        kept=tuple(ticket.id for ticket in existing.kept),
        renamed=renamed,
    )


# --- approval -----------------------------------------------------------------------------


def _invalid_problem(invalid: InvalidTicket) -> PlanProblem:
    match = FILE_NAME_RE.fullmatch(invalid.file_name)
    prefix = match["prefix"] if match else ""
    ids = (prefix,) if TICKET_ID_RE.fullmatch(prefix) else ()
    return PlanProblem("invalid_ticket", ids, "; ".join(invalid.errors))


def plan_problems(
    tickets: Sequence[Ticket],
    invalid: Sequence[InvalidTicket] = (),
    *,
    gates: Collection[str],
    home: NotesHome = ROOT,
) -> list[PlanProblem]:
    """Invalid files, the scheduler's graph problems, open tickets with no "Done when"
    items (the reviewer has nothing to check them against), then items whose check is
    wrong for a project with ``gates``. These block approval; ``criteria_warnings`` are
    the ones that don't."""
    problems = [_invalid_problem(ticket) for ticket in invalid]
    problems += validate_plan(tickets)
    problems += [
        PlanProblem("missing_done_when", (ticket.id,), f"{ticket.id} has no 'Done when'")
        for ticket in tickets
        if ticket.meta.status != "done" and not ticket.done_when
    ]
    return problems + check_problems(tickets, gates, home)


@dataclass(frozen=True)
class WaitingStack:
    """The stack a draft plan was made for, which approving it applies."""

    stack: PlannedStack
    problem: str | None
    """Why it can't be applied any more."""
    setup: str | None = None
    """The ticket that sets a new stack up."""

    def setup_problems(self, tickets: Sequence[Ticket]) -> list[PlanProblem]:
        return setup_problems(tickets, self.setup) if self.setup else []


def template_files(workspace: Path) -> dict[str, int]:
    """The files that only the draft plan's template brings, with their sizes."""
    try:
        plan = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
        found = dict(plan.get(TEMPLATE_FILES) or {})
    except (OSError, ValueError, AttributeError, TypeError):
        return {}
    return {path: size for path, size in found.items() if isinstance(size, int)}


def _is_applied(settings: Project, choice: Choice, setup: object, workspace: Path) -> bool:
    """Whether an approval that commits the plan stopped right after that commit."""
    if settings.plan != "repository":
        return False
    if choice.template is None:
        approved = read_setup(workspace)
        return approved is not None and approved.ticket == setup
    return settings.template is not None and settings.template.name == choice.template


def waiting_stack(settings: Project, workspace: Path) -> WaitingStack | None:
    """The stored choice while the plan in ``plan.json`` waits for it, else None."""
    choice = read_choice(workspace)
    try:
        plan = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
        template, stack, setup = (plan.get(key) for key in ("template", "stack", "setup"))
    except (OSError, ValueError, AttributeError):
        return None
    if choice is None or (template is None and stack is None):
        return None
    chosen = choice.stack.model_dump(mode="json") if choice.stack else None
    if _is_applied(settings, choice, setup, workspace):  # only its removal is left
        return None
    same = (template, stack) == (choice.template, chosen) and still_fits(settings, choice)
    if not same or (chosen is not None and not isinstance(setup, str)):
        return WaitingStack(planned_stack(settings, choice), STACK_CHANGED)
    return WaitingStack(planned_stack(settings, choice), None, setup if chosen else None)

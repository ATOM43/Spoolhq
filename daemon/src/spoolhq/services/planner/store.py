"""Draft ticket files, the hashes that tell which drafts the user edited, and approval.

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
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from spoolhq.core.ids import TICKET_ID_RE, id_key, slugify
from spoolhq.services.notes import ROOT, FolderFiles, NotesHome, notes_home
from spoolhq.services.planner.checks import GATE, check_problems, declared_gates, marker
from spoolhq.services.planner.criteria import NO_INTERFACE, ticket_unanchored, unanchored
from spoolhq.services.planner.model import PlanInvalid, PlannedTicket, PlannerError
from spoolhq.services.planner.screens import screen_warnings, unknown_screens
from spoolhq.services.planner.setup import setup_problems
from spoolhq.services.planner.ui_claims import UI_SPEC_FILE
from spoolhq.services.projects import Project, ProjectError, load_project, project_dir
from spoolhq.services.projects.yaml_io import dump, to_node
from spoolhq.services.scheduler import (
    PlanProblem,
    SchedulerError,
    TicketLockedError,
    check_transition,
    ticket_files_lock,
    used_ids,
    validate_plan,
)
from spoolhq.services.stack import (
    STACK_FILE,
    Choice,
    PlannedStack,
    apply_stack,
    can_choose,
    planned_stack,
    read_choice,
    read_setup,
)
from spoolhq.services.tickets import (
    InvalidTicket,
    Ticket,
    TicketError,
    TicketListing,
    list_tickets,
    render_ticket,
    tickets_dir,
)
from spoolhq.services.tickets.errors import source_name
from spoolhq.services.tickets.store import FILE_NAME_RE
from spoolhq.services.uispec import parse_ui_spec

logger = logging.getLogger(__name__)

PLAN_FILE = ".spoolhq/plan.json"
STACK_CHANGED = (
    "The repository or project.yaml changed since the plan was made. Generate the plan again"
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def render_draft(planned: PlannedTicket, test_command: str) -> str:
    """The text of a ``draft`` ticket file that round-trips through the tickets store.
    ``needs_examples`` is always written, empty when the planner gave none: its presence
    marks the ticket as generated, so ``unanchored_criteria`` applies to it."""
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
    if planned.allow_deletions:
        frontmatter["allow_deletions"] = list(planned.allow_deletions)
    frontmatter["needs_examples"] = planned.needs_examples or ""
    items = done_when_items(planned, test_command)
    if unanchored([text for text, _ in items], planned.needs_examples):
        frontmatter["unanchored_criteria"] = True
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


def _recorded(workspace: Path) -> dict[str, str]:
    """The hashes in ``plan.json``; a missing or unreadable file records nothing."""
    try:
        data = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
        tickets = data["tickets"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if not isinstance(tickets, dict):
        return {}
    return {key: value for key, value in tickets.items() if isinstance(value, str)}


def _split(project: str, listing: TicketListing, projects_dir: Path) -> Existing:
    folder = tickets_dir(project, projects_dir=projects_dir)
    recorded = _recorded(project_dir(project, projects_dir))
    kept: list[Ticket] = []
    replaceable: list[Ticket] = []
    for ticket in listing.tickets:
        current = sha256((folder / ticket.file_name).read_bytes())
        if ticket.meta.status == "draft" and recorded.get(ticket.id) == current:
            replaceable.append(ticket)
        else:
            kept.append(ticket)
    return Existing(tuple(kept), tuple(replaceable))


def load_existing(project: str, *, projects_dir: Path) -> Existing:
    """Split the project's tickets; raises PlannerError if any ticket file is invalid."""
    try:
        with ticket_files_lock(tickets_dir(project, projects_dir=projects_dir).parent):
            listing = list_tickets(project, projects_dir=projects_dir)
            existing = _split(project, listing, projects_dir)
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


def _replace_all(writes: Mapping[Path, str], deletes: Sequence[Path]) -> None:
    """Write and delete every file, or change nothing.

    Each new text is staged as a hidden temp file next to its target (the tickets store
    ignores hidden files); then the old files are moved aside and the staged ones
    renamed into place. Any error restores the old files.
    """
    staged: dict[Path, Path] = {}
    moved: dict[Path, Path] = {}
    placed: list[Path] = []
    try:
        for target, text in writes.items():
            temp = target.with_name(f".{target.name}.plan-tmp")
            staged[target] = temp
            temp.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(text, encoding="utf-8", newline="\n")
        for target in [*writes, *deletes]:
            if target.exists() and target not in moved:
                backup = target.with_name(f".{target.name}.plan-bak")
                target.replace(backup)
                moved[target] = backup
        for target, temp in staged.items():
            temp.replace(target)
            placed.append(target)
    except BaseException:
        for target in placed:
            target.unlink(missing_ok=True)
        for target, backup in moved.items():
            backup.replace(target)
        for temp in staged.values():
            temp.unlink(missing_ok=True)
        raise
    for backup in moved.values():
        backup.unlink(missing_ok=True)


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
) -> Written | None:
    """Write ``drafts`` (file name → text) against the tickets there are now, read again under
    ``ticket_files_lock``: the drafts the planner wrote and nobody edited since are replaced,
    everything else is kept, and a new ticket whose number was taken gets the next free one.
    The new hashes go to ``plan.json``, with the stack the plan waits for (``choice``) and
    the ticket that sets a new one up (``setup``), and that the plan has a UI spec
    (``ui_spec``). None, with nothing changed, if ``cancel`` is set."""
    workspace = project_dir(project, projects_dir)
    try:
        used = used_ids(project, workspace, projects_dir=projects_dir)  # runs git, so before
        with ticket_files_lock(workspace):
            if cancel is not None and cancel.is_set():
                return None
            at = now or datetime.now(UTC)
            return _write_plan(project, drafts, used, projects_dir, at, choice, setup, ui_spec)
    except (OSError, TicketError, SchedulerError) as exc:
        raise PlannerError(f"cannot write the plan; nothing changed: {exc}") from exc


def _write_plan(
    project: str,
    drafts: Mapping[str, str],
    used: Collection[str],
    projects_dir: Path,
    now: datetime,
    choice: Choice | None,
    setup: str | None,
    ui_spec: bool,
) -> Written:
    workspace = project_dir(project, projects_dir)
    folder = tickets_dir(project, projects_dir=projects_dir)
    listing = list_tickets(project, projects_dir=projects_dir)
    existing = _split(project, listing, projects_dir)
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
    if choice is not None and choice.stack is None:
        record["template"] = choice.template
    elif choice is not None and choice.stack is not None and setup is not None:
        record["stack"] = choice.stack.model_dump(mode="json")
        record["setup"] = renamed.get(setup, setup)
    if ui_spec:  # a ticket that is done by now builds none of its screens
        done = [ticket.id for ticket in existing.kept if ticket.meta.status == "done"]
        record["ui_spec"] = {"done": done}
    writes = {folder / name: text for name, text in files.items()}
    writes[workspace / PLAN_FILE] = json.dumps(record, indent=2) + "\n"
    _replace_all(writes, [folder / ticket.file_name for ticket in gone])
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
    same = (template, stack) == (choice.template, chosen) and can_choose(settings)
    if not same or (chosen is not None and not isinstance(setup, str)):
        return WaitingStack(planned_stack(settings, choice), STACK_CHANGED)
    return WaitingStack(planned_stack(settings, choice), None, setup if chosen else None)


def screen_findings(
    settings: Project, workspace: Path, tickets: Sequence[Ticket]
) -> tuple[list[PlanProblem], list[PlanProblem]]:
    """The screens of a draft made with a UI spec against ``UI.md`` as it is now: what blocks
    approval, then the warnings. Both empty for any other plan, and when ``UI.md`` is
    missing, has errors or is turned off."""
    if not settings.context.ui_spec or all(t.meta.status != "draft" for t in tickets):
        return [], []
    try:
        plan = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
        done = plan["ui_spec"]["done"]
        spec = parse_ui_spec((workspace / UI_SPEC_FILE).read_text(encoding="utf-8")).spec
    except (OSError, ValueError, KeyError, TypeError):
        return [], []
    if spec is None or not isinstance(done, list):
        return [], []
    return unknown_screens(tickets, spec), screen_warnings(tickets, spec, done)


def approve_plan(project: str, *, projects_dir: Path) -> tuple[str, ...]:
    """Move every draft to ``ready`` in one step, after checking the whole plan. A plan
    made for a chosen template first puts it into the repository, and one for a new stack
    sets its commands (``apply_stack``).

    ``unanchored_criteria`` never blocks; the flag is stored on each approved ticket.
    Raises PlanInvalid listing every ``plan_problems`` problem, else PlannerError for
    refused transitions, a template that can't be applied or ``nothing to approve`` when
    there are no drafts; then nothing changes. Returns the approved ids. Holds
    ``ticket_files_lock``.
    """
    try:
        with ticket_files_lock(tickets_dir(project, projects_dir=projects_dir).parent):
            # Read under the lock: applying a template writes the settings back.
            settings = load_project(project, projects_dir=projects_dir)
            return _approve(project, settings, projects_dir)
    except (TicketError, ProjectError, TicketLockedError) as exc:
        raise PlannerError(str(exc)) from exc


def _approve(project: str, settings: Project, projects_dir: Path) -> tuple[str, ...]:
    workspace = project_dir(project, projects_dir)
    waiting = waiting_stack(settings, workspace)
    if waiting is not None:
        settings = waiting.stack.settings
    listing = list_tickets(project, projects_dir=projects_dir)
    gates, home = declared_gates(settings), notes_home(FolderFiles(settings.repo_path))
    problems = plan_problems(listing.tickets, listing.invalid, gates=gates, home=home)
    problems += waiting.setup_problems(listing.tickets) if waiting else []
    problems += screen_findings(settings, workspace, listing.tickets)[0]
    if problems:
        raise PlanInvalid(problems)
    drafts = [ticket for ticket in listing.tickets if ticket.meta.status == "draft"]
    if not drafts:
        raise PlannerError("nothing to approve")
    refused = []
    for ticket in drafts:
        try:
            check_transition(ticket, "ready", listing.tickets)
        except SchedulerError as exc:
            refused.append(str(exc))
    if refused:
        raise PlannerError("cannot approve the plan: " + "; ".join(refused))
    if waiting is not None and waiting.problem:
        raise PlannerError(waiting.problem)
    folder = tickets_dir(project, projects_dir=projects_dir)
    writes: dict[Path, str] = {}
    for ticket in drafts:
        ticket.meta.status = "ready"
        # Recomputed so the flag on the approved ticket reflects the user's edits.
        ticket.meta.unanchored_criteria = ticket_unanchored(ticket)
        writes[folder / ticket.file_name] = render_ticket(ticket)
    applied = (
        apply_stack(waiting.stack, setup_ticket=waiting.setup, projects_dir=projects_dir)
        if waiting
        else nullcontext()
    )
    try:
        with applied:
            _replace_all(writes, [])
    except OSError as exc:
        names = ", ".join(source_name(ticket.file_name) for ticket in drafts)
        raise PlannerError(f"cannot approve; nothing changed ({names}): {exc}") from exc
    if waiting is not None:
        try:
            (workspace / STACK_FILE).unlink(missing_ok=True)
        except OSError:  # approved all the same; the next plan ignores the file
            logger.warning("cannot delete the stored stack", extra={"project": project})
    return tuple(ticket.id for ticket in drafts)

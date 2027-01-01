"""Approving a plan: its UI spec and its stack go into the repository, then every draft
becomes ``ready``. With the plan in the repository the tickets go there too: see
``approval_commit.py``."""

import logging
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

from spoolhq.services.notes import FolderFiles, notes_home
from spoolhq.services.planner.approval_commit import approve_in_repository, finish_approval
from spoolhq.services.planner.checks import declared_gates
from spoolhq.services.planner.criteria import ticket_unanchored
from spoolhq.services.planner.features import brief_problems
from spoolhq.services.planner.model import PlanInvalid, PlannerError
from spoolhq.services.planner.store import plan_problems, waiting_stack
from spoolhq.services.planner.ui_before import drop_kept
from spoolhq.services.planner.ui_commit import COMMITTED, check_ui, commit_ui
from spoolhq.services.projects import Project, ProjectError, load_project, run_data_dir
from spoolhq.services.scheduler import (
    SchedulerError,
    TicketLockedError,
    check_transition,
    ticket_files_lock,
)
from spoolhq.services.stack import STACK_FILE, apply_stack
from spoolhq.services.tickets import (
    TicketError,
    list_tickets,
    project_run_data,
    render_ticket,
    replace_all,
    ticket_path,
)
from spoolhq.services.tickets.errors import source_name

logger = logging.getLogger(__name__)


def approve_plan(
    project: str, *, projects_dir: Path, report: Callable[[str], None] = lambda _line: None
) -> tuple[str, ...]:
    """Move every draft to ``ready`` in one step, after checking the whole plan. A plan
    with a UI spec first commits it (``commit_ui``; ``report`` gets a line per commit). Then
    one made for a chosen template puts it into the repository, and one for a new stack
    sets its commands (``apply_stack``).

    ``unanchored_criteria`` never blocks; the flag is stored on each approved ticket.
    Raises PlanInvalid listing every ``plan_problems`` problem, else PlannerError for
    refused transitions, a spec that can't be committed, a template that can't be applied or
    ``nothing to approve`` when there are no drafts; then no ticket changes, and only the
    spec's commits stay. Returns the approved ids. Holds
    ``ticket_files_lock``.
    """
    try:
        with ticket_files_lock(project_run_data(project, projects_dir=projects_dir)):
            # Read under the lock: applying a template writes the settings back.
            settings = load_project(project, projects_dir=projects_dir)
            return _approve(project, settings, projects_dir, report)
    except (TicketError, ProjectError, TicketLockedError) as exc:
        raise PlannerError(str(exc)) from exc


def _approve(
    project: str, settings: Project, projects_dir: Path, report: Callable[[str], None]
) -> tuple[str, ...]:
    workspace = run_data_dir(project, projects_dir)
    in_repository = settings.plan == "repository"
    if in_repository and (approved := finish_approval(settings, projects_dir)):
        return approved
    waiting = waiting_stack(settings, workspace)
    if waiting is not None:
        settings = waiting.stack.settings
    listing = list_tickets(project, projects_dir=projects_dir)
    gates, home = declared_gates(settings), notes_home(FolderFiles(settings.repo_path))
    problems = plan_problems(listing.tickets, listing.invalid, gates=gates, home=home)
    problems += waiting.setup_problems(listing.tickets) if waiting else []
    problems += brief_problems(listing.tickets, workspace)
    ui = check_ui(settings, workspace, listing.tickets)
    problems += ui.problems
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
    for ticket in drafts:
        # Recomputed so the flag on the approved ticket reflects the user's edits.
        ticket.meta.unanchored_criteria = ticket_unanchored(ticket)
    if in_repository:
        approve_in_repository(settings, drafts, waiting, ui, projects_dir, report)
        return tuple(ticket.id for ticket in drafts)
    if ui.spec is not None:
        commit_ui(settings, workspace, ui.spec, report, ui.work)
    writes: dict[Path, str] = {}
    for ticket in drafts:
        ticket.meta.status = "ready"
        path = ticket_path(project, ticket.file_name, projects_dir=projects_dir)
        writes[path] = render_ticket(ticket)
    applied = (
        apply_stack(waiting.stack, setup_ticket=waiting.setup, projects_dir=projects_dir)
        if waiting
        else nullcontext()
    )
    try:
        with applied:
            replace_all(writes, [])
    except (OSError, ProjectError) as exc:
        text = str(exc)
        if isinstance(exc, OSError):
            names = ", ".join(source_name(ticket.file_name) for ticket in drafts)
            text = f"cannot approve; nothing changed ({names}): {exc}"
        raise PlannerError(f"{text}. {COMMITTED}" if ui.spec else text) from exc
    drop_kept(workspace)
    if waiting is not None:
        try:
            (workspace / STACK_FILE).unlink(missing_ok=True)
        except OSError:  # approved all the same; the next plan ignores the file
            logger.warning("cannot delete the stored stack", extra={"project": project})
    return tuple(ticket.id for ticket in drafts)

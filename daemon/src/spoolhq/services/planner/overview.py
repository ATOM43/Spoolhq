"""The plan as the Tickets tab reviews it: its state, its size and every problem that
stops it from being approved, plus warnings that don't."""

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from spoolhq.services.git import GitError
from spoolhq.services.notes import FolderFiles, notes_home
from spoolhq.services.planner.checks import declared_gates, unvalidated_warning
from spoolhq.services.planner.criteria import criteria_warnings, interface_warnings
from spoolhq.services.planner.draft_warnings import draft_warnings, not_built, understood
from spoolhq.services.planner.features import brief_problems
from spoolhq.services.planner.model import NotBuilt, Understood
from spoolhq.services.planner.store import (
    PLAN_FILE,
    plan_problems,
    template_files,
    waiting_stack,
)
from spoolhq.services.planner.ui_commit import UiCommit, check_ui, drafted_with_ui
from spoolhq.services.planner.ui_spec_view import ui_spec_warning
from spoolhq.services.projects import Project, load_project, run_data_dir
from spoolhq.services.scheduler import InputProblem, PlanProblem, input_problems
from spoolhq.services.stack import PlannedStack
from spoolhq.services.tickets import Ticket, list_tickets

logger = logging.getLogger(__name__)

PlanState = Literal["none", "planning", "draft", "approved"]


@dataclass(frozen=True)
class PlanOverview:
    state: PlanState
    generated_at: str | None
    """When the planner last wrote the plan (``plan.json``); None if it never did."""
    ticket_count: int
    """The drafts while the plan is a draft (what approving moves), else every ticket."""
    total_h: float
    problems: tuple[PlanProblem, ...]
    warnings: tuple[PlanProblem, ...] = ()
    """``unanchored_criteria`` and ``undeclared_interface`` per ticket, one
    ``unvalidated_checks`` for items with no check, one ``ui_spec`` for what to look at in
    a draft's UI spec, one ``uncovered_screens``, ``ui_shell`` for who builds the app's
    shell, ``ui_spec_edited`` per committed file that approving replaces, one
    ``small_tickets``, ``unmatched_deletions`` per ticket, ``unrunnable_command`` per
    command that an item names and nobody runs, and what the comparison with the task left
    (``task_checks``), ``large_ticket`` and
    ``not_understood`` among it: shown in the banner, never blocking approval."""
    stack: PlannedStack | None = None
    """What approving the drafts applies: a template, or a new stack."""
    setup_ticket: str | None = None
    """The ticket that sets a new stack up."""
    ui_commit: UiCommit | None = None
    """What approving the drafts commits for the UI."""
    missing_inputs: tuple[InputProblem, ...] = ()
    """The drafts' ``inputs`` that aren't committed, or are empty: read again each time."""
    not_built: tuple[NotBuilt, ...] = ()
    """The parts of the task that the draft plan doesn't build."""
    understood: tuple[Understood, ...] = ()
    """How the planner read the task, its own assumptions first."""
    feature: str | None = None
    """The feature whose drafts wait for approval; None for a plan of the whole product."""


def generated_at(workspace: Path) -> str | None:
    """When the planner last wrote the plan; None if it never did."""
    try:
        value = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))["generated_at"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return value if isinstance(value, str) else None


def missing_inputs(
    drafts: Sequence[Ticket], settings: Project, workspace: Path, *, template: bool
) -> tuple[InputProblem, ...]:
    """What isn't fine among the drafts' ``inputs``. With ``template``, the files that the
    waiting template brings count as there. Nothing when git can't say."""
    try:
        added = template_files(workspace) if template else None
        return tuple(input_problems(drafts, settings, added))
    except GitError as exc:
        logger.warning("can't check the drafts' inputs", extra={"error": str(exc)})
        return ()


def plan_overview(project: str, *, projects_dir: Path, planning: bool = False) -> PlanOverview:
    """The project's plan; raises TicketError for an unknown project, ProjectError for an
    invalid ``project.yaml``."""
    listing = list_tickets(project, projects_dir=projects_dir)
    settings = load_project(project, projects_dir=projects_dir)
    workspace = run_data_dir(project, projects_dir)
    drafts = [ticket for ticket in listing.tickets if ticket.meta.status == "draft"]
    waiting = waiting_stack(settings, workspace) if drafts else None
    if waiting is not None:
        settings = waiting.stack.settings
    gates, home = declared_gates(settings), notes_home(FolderFiles(settings.repo_path))
    state: PlanState = (
        "planning" if planning else "draft" if drafts else "approved" if listing.tickets else "none"
    )
    counted = drafts or listing.tickets
    hours = sum((Decimal(str(ticket.meta.estimate_h)) for ticket in counted), Decimal(0))
    problems = plan_problems(listing.tickets, listing.invalid, gates=gates, home=home)
    problems += waiting.setup_problems(listing.tickets) if waiting else []
    problems += brief_problems(drafts, workspace)
    ui = check_ui(settings, workspace, listing.tickets)
    problems += ui.problems
    if waiting is not None and waiting.problem:
        problems.append(PlanProblem("stack_changed", (), waiting.problem))
    feature = next((t.meta.feature for t in drafts if t.meta.feature), None)
    # A feature that changes no screen has nothing to do with the ``UI.md`` that lies there.
    with_ui = feature is None or drafted_with_ui(workspace, drafts) is not None
    return PlanOverview(
        state=state,
        generated_at=generated_at(workspace),
        ticket_count=len(counted),
        total_h=float(hours),
        problems=tuple(problems),
        warnings=(
            *criteria_warnings(listing.tickets),
            *interface_warnings(listing.tickets),
            *unvalidated_warning(listing.tickets),
            *(ui_spec_warning(settings, workspace) if drafts and with_ui else ()),
            *ui.warnings,
            *draft_warnings(
                listing.tickets,
                workspace,
                waiting.setup if waiting else None,
                settings.commands,
                settings.context.max_ticket_lines,
            ),
        ),
        stack=waiting.stack if waiting else None,
        setup_ticket=waiting.setup if waiting else None,
        ui_commit=ui.commit,
        missing_inputs=missing_inputs(drafts, settings, workspace, template=waiting is not None),
        not_built=not_built(listing.tickets, workspace),
        understood=understood(listing.tickets, workspace),
        feature=feature,
    )

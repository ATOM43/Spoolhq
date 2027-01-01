"""Approving a plan that lives in the repository: one commit has all of it.

The order makes a stop at any point harmless. New images and a chosen template are committed
first, and a second approval finds them there. Then the state file says ``ready``, which
means nothing while the tickets aren't in the repository. The commit is the approval. The
drafts go last: until then they say what an approved ticket says, and count as nothing.
"""

import logging
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from pathlib import Path

from spoolhq.services.git import GitError, branch_sha
from spoolhq.services.planner.model import PlannerError
from spoolhq.services.planner.store import WaitingStack
from spoolhq.services.planner.ui_before import drop_kept
from spoolhq.services.planner.ui_commit import (
    UiCheck,
    commit_new_images,
    record_committed,
    spec_changes,
)
from spoolhq.services.projects import (
    Plan,
    Project,
    ProjectError,
    change_plan,
    check_change,
    plan_in,
    run_data_dir,
)
from spoolhq.services.stack import STACK_FILE, apply_stack, stack_files
from spoolhq.services.tickets import (
    Ticket,
    TicketError,
    TicketState,
    approved_path,
    check_approved,
    check_briefs,
    drop_brief_drafts,
    drop_leftovers,
    find_brief,
    list_tickets,
    render_approved,
    write_states,
)

logger = logging.getLogger(__name__)

MAX_LISTED = 60
"""A longer list of ids doesn't fit a commit's subject."""


def id_ranges(ids: Sequence[str]) -> str:
    """``T01, T04 to T09``; only how many there are when that gets too long."""
    runs: list[list[str]] = []
    for ticket_id in sorted(ids, key=lambda i: int(i[1:])):
        if runs and int(ticket_id[1:]) == int(runs[-1][-1][1:]) + 1:
            runs[-1].append(ticket_id)
        else:
            runs.append([ticket_id])
    text = ", ".join(", ".join(run) if len(run) < 3 else f"{run[0]} to {run[-1]}" for run in runs)
    return text if len(text) <= MAX_LISTED else f"{len(ids)} tickets"


def approve_in_repository(
    settings: Project,
    drafts: Sequence[Ticket],
    waiting: WaitingStack | None,
    ui: UiCheck,
    projects_dir: Path,
    report: Callable[[str], None],
) -> None:
    """Commit the plan with ``drafts`` as approved tickets. The caller has checked the plan and
    holds ``ticket_files_lock``. Raises PlannerError, ProjectError or TicketError; then only
    the commits of new images, and of a template that is on GitHub, stay."""
    name, workspace = settings.name, run_data_dir(settings.name, projects_dir)
    plan = plan_in(workspace)
    files = {approved_path(t.file_name): render_approved(t).encode("utf-8") for t in drafts}
    features = sorted({t.meta.feature for t in drafts if t.meta.feature})
    briefs = [find_brief(plan, feature) for feature in features]
    files |= {brief.path: brief.source for brief in briefs if not brief.committed}
    if not any(brief.kind == "bug" for brief in briefs):  # its plan needs no confirmed spec
        files |= plan.spec_to_approve(name)
    if waiting is not None:
        files |= stack_files(waiting.stack, waiting.setup, plan)

    def check(changed: Plan) -> None:
        check_approved(changed, [ticket.file_name for ticket in drafts])
        check_briefs(changed, [brief.path for brief in briefs])

    check_change(name, plan, files, check=check)
    states = {t.id: TicketState(status="ready", tracker_ref=t.meta.tracker_ref) for t in drafts}
    message = f"docs: approve {id_ranges([ticket.id for ticket in drafts])}"
    message += f" for {', '.join(features)}" if features else ""
    images = ui.spec is not None and commit_new_images(settings, report)
    try:
        with apply_stack(waiting.stack, projects_dir=projects_dir) if waiting else nullcontext():
            take_back = write_states(workspace, states)
            try:
                sha = change_plan(
                    name,
                    plan,
                    files,
                    message,
                    remote=settings.git.remote,
                    check=check,
                    also=lambda: spec_changes(settings, ui),
                )
            except BaseException:
                take_back()
                raise
    except (OSError, ProjectError, TicketError, PlannerError) as exc:
        done = ". The reference images are already committed" if images else ""
        raise PlannerError(f"{exc}{done}") from exc
    if sha is not None:
        report(f"committed the plan ({sha[:7]})")
    _clean_up(settings, workspace, ui=ui.spec is not None)


def finish_approval(settings: Project, projects_dir: Path) -> tuple[str, ...]:
    """Remove what an approval that stopped after its commit left behind, when nothing else
    waits for approval; the ids of its tickets. Empty when there is no such approval."""
    workspace = run_data_dir(settings.name, projects_dir)
    listing = list_tickets(settings.name, projects_dir=projects_dir)
    if listing.invalid or any(ticket.meta.status == "draft" for ticket in listing.tickets):
        return ()
    return tuple(_clean_up(settings, workspace, ui=settings.context.ui_spec))


def _clean_up(settings: Project, workspace: Path, *, ui: bool) -> list[str]:
    """Remove the drafts that are in the repository now; their ids. What can't be removed is
    ignored until the next change."""
    ids: list[str] = []
    try:
        ids = drop_leftovers(workspace)
        drop_brief_drafts(plan_in(workspace))
        plan_in(workspace).drop_spec_draft()
        if ids:
            (workspace / STACK_FILE).unlink(missing_ok=True)
        if ids and ui:
            tip = branch_sha(settings.repo_path, settings.default_branch)
            record_committed(settings, workspace, tip)
    except (OSError, GitError, ProjectError, TicketError) as exc:
        logger.warning(
            "approved, but not cleaned up", extra={"project": settings.name, "error": str(exc)}
        )
    if ids:  # without them nothing was approved
        drop_kept(workspace)
    return ids

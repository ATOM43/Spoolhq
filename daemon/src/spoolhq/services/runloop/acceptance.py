"""Acceptance cases in a run (T70).

Before a generated ticket's worktree exists, ``prepare_cases`` makes sure its cases are on
the default branch: if there is no case file there, the planner's backend writes one
(``services.planner.author_cases``) and SpoolHQ commits it, so the implementer starts
from a base that already holds them. A ticket whose criteria the pass can't express
waits in ``awaiting_approval`` with the item that defeated it, and never runs; approving
it (``release_held``) puts it back to ``ready`` for another try once the user has fixed
its "Done when" or written the file. ``acceptance_gate`` runs the cases after ``smoke``.
The implementer's diff may not touch anything under ``gates.acceptance_dir``
(``guards.edited_cases``). See ``docs/gates.md#acceptance``.
"""

import os
import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from spoolhq.services.gates import (
    GATE_OK,
    SMOKE,
    Case,
    CaseError,
    GateResult,
    GateRun,
    GateStatus,
    case_path,
    dump_cases,
    gate_env,
    load_cases,
    parse_cases,
    run_acceptance,
)
from spoolhq.services.git import GitError, commit_file, run_git
from spoolhq.services.planner import Authored, author_cases
from spoolhq.services.planner.criteria import is_test_item
from spoolhq.services.projects import CONTEXT_FILE, Project
from spoolhq.services.runloop.model import Agents, RunContext, record_phase
from spoolhq.services.runs import EventKind, Run, RunLog, RunStatus, attempt_dir
from spoolhq.services.scheduler import apply_transition
from spoolhq.services.tickets import Ticket

COMMIT_MESSAGE = "spool: {ticket} acceptance cases"
HELD = (
    "{ticket}'s acceptance cases couldn't be written: {reason}. Edit its Done when, or write "
    "{path} on {branch} yourself, then approve it to try again"
)
NOT_CHECKED = "not checked: {ticket} has no acceptance cases"
UNANCHORED = "not checked: {ticket} carries unanchored_criteria, so no acceptance cases exist"


@dataclass(frozen=True)
class MainCases:
    """A ticket's case file on the default branch: its path and text, and its cases or
    why they don't parse."""

    path: str
    text: str
    cases: tuple[Case, ...]
    error: str | None


def main_cases(settings: Project, ticket_id: str) -> MainCases | None:
    """The ticket's case file as committed on the default branch; ``None`` without one."""
    path = case_path(settings.gates.acceptance_dir, ticket_id)
    shown = run_git(["show", f"{settings.default_branch}:{path}"], settings.repo_path)
    if shown.returncode != 0:
        return None
    try:
        return MainCases(path, shown.stdout, parse_cases(shown.stdout, ticket_id), None)
    except CaseError as exc:
        return MainCases(path, shown.stdout, (), str(exc))


def case_counts(settings: Project, ticket_ids: Iterable[str]) -> dict[str, int]:
    """How many cases each ticket has, for the ticket list; tickets with no file or an
    invalid one are left out. shortcut: reads the main checkout's files, not the default
    branch, to skip a git call per ticket on a list the app polls; a checkout on another
    branch shows that branch's counts. Upgrade if that confuses anyone."""
    counts: dict[str, int] = {}
    for tid in ticket_ids:
        try:
            cases = load_cases(settings.repo_path, settings.gates.acceptance_dir, tid)
        except (CaseError, OSError):
            continue
        if cases is not None:
            counts[tid] = len(cases)
    return counts


def wants_cases(ticket: Ticket) -> bool:
    """Generated tickets get an authoring pass (a ``needs_examples`` key marks them, as for
    ``unanchored_criteria``), unless flagged unanchored or with no item but the test one."""
    items = [item.text for item in ticket.done_when if not is_test_item(item.text)]
    return (
        ticket.meta.needs_examples is not None
        and not ticket.meta.unanchored_criteria
        and bool(items)
    )


def needs_authoring(settings: Project, ticket: Ticket) -> bool:
    """Whether starting ``ticket`` runs the authoring pass first (an agent: not quick)."""
    return wants_cases(ticket) and main_cases(settings, ticket.id) is None


def _hold(settings: Project, run_log: RunLog, run: Run, ticket: Ticket, why: str) -> str:
    path = case_path(settings.gates.acceptance_dir, ticket.id)
    reason = HELD.format(ticket=ticket.id, reason=why, path=path, branch=settings.default_branch)
    record_phase(run_log, run.id, "acceptance", f"{ticket.id} · acceptance · {why}")
    run_log.set_run_status(run.id, RunStatus.AWAITING_APPROVAL, reason)
    return reason


def prepare_cases(
    settings: Project,
    workspace: Path,
    run_log: RunLog,
    run: Run,
    ticket: Ticket,
    agents: Agents | None,
    home: Path,
    *,
    projects_dir: Path,
) -> str | None:
    """Make sure ``ticket``'s cases are on the default branch before its worktree exists,
    written by the planner's runner (``agents``' when given, built only if needed).
    Returns why the ticket can't run (it is then ``awaiting_approval``), else ``None``."""
    tid = ticket.id
    found = main_cases(settings, tid)
    if found is not None and found.error is not None:
        why = f"{found.path} on {settings.default_branch} is invalid ({found.error})"
        reason = _hold(settings, run_log, run, ticket, why)
    elif found is not None or not wants_cases(ticket):
        return None
    else:
        record_phase(run_log, run.id, "acceptance", f"{tid} · acceptance · writing cases")
        try:
            spec: str | None = (workspace / CONTEXT_FILE).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            spec = None
        runner = (agents.planner or agents.implementer) if agents else None
        runner = runner or settings.agents.runner_for("planner")
        try:
            authored = author_cases(
                settings, ticket, runner, spec=spec, home=home, cancel=threading.Event()
            )
        except Exception as exc:  # noqa: BLE001 - any failure holds the ticket, never a stuck run
            authored = Authored(error=f"the authoring pass failed: {exc}")
        usage = {"input_tokens": authored.input_tokens, "output_tokens": authored.output_tokens}
        run_log.append_event(
            run.id,
            EventKind.LOG,
            {"message": "acceptance authoring", **usage, "cost": authored.cost_micro_usd},
        )
        if authored.cases:
            return _commit(settings, run_log, run, ticket, authored.cases, projects_dir)
        why = authored.inexpressible or authored.error or "no cases came back"
        reason = _hold(settings, run_log, run, ticket, why)
    apply_transition(settings.name, tid, "awaiting_approval", projects_dir=projects_dir)
    return reason


def _commit(
    settings: Project,
    run_log: RunLog,
    run: Run,
    ticket: Ticket,
    cases: tuple[Case, ...],
    projects_dir: Path,
) -> str | None:
    path = case_path(settings.gates.acceptance_dir, ticket.id)
    data = dump_cases(ticket.id, cases).encode("utf-8")
    message = COMMIT_MESSAGE.format(ticket=ticket.id)
    try:
        sha = commit_file(settings.repo_path, settings.default_branch, path, data, message)
    except GitError as exc:
        reason = f"cannot commit {ticket.id}'s acceptance cases: {exc}"
        run_log.set_run_status(run.id, RunStatus.BLOCKED, reason)
        apply_transition(settings.name, ticket.id, "blocked", projects_dir=projects_dir)
        return reason
    text = f"{len(cases)} cases committed to {settings.default_branch} ({(sha or '')[:7]})"
    record_phase(run_log, run.id, "acceptance", f"{ticket.id} · acceptance · {text}")
    return None


def release_held(run_log: RunLog, run: Run, settings: Project, *, projects_dir: Path) -> Run:
    """Approve a ticket the authoring pass held (it has no attempts): back to ``ready``, so
    the next run writes its cases again, or uses the file the user committed."""
    record_phase(run_log, run.id, "released", f"{run.ticket_id} · released for another try")
    apply_transition(settings.name, run.ticket_id, "ready", projects_dir=projects_dir)
    return run_log.set_run_status(run.id, RunStatus.CANCELLED, "approved: back to ready")


def acceptance_gate(ctx: RunContext, commands: GateRun) -> GateResult:
    """Run the ticket's cases in its worktree, after the command gates. Skipped when
    install or smoke failed: the app can't be judged by its own criteria then."""
    settings, tid = ctx.project.gates, ctx.ticket_id
    statuses = {result.name: result.status for result in commands.results}
    log = attempt_dir(ctx.workspace, ctx.run_log.list_attempts(ctx.run.id)[-1]) / "acceptance.log"

    def run(cases: tuple[Case, ...], note: str) -> GateResult:
        return run_acceptance(
            ctx.worktree.path,
            cases,
            start=settings.acceptance.start or ctx.project.commands.start,
            allowed=list(ctx.project.commands.for_implementer().values()),
            env=gate_env(os.environ, platform=sys.platform),
            timeout_s=settings.acceptance.timeout_s,
            log_path=log,
            not_checked=note,
        )

    failed = [name for name in ("install", SMOKE) if statuses.get(name) not in (None, *GATE_OK)]
    if failed:
        return replace(run((), f"skipped: {failed[0]} failed"), status=GateStatus.SKIPPED)
    if ctx.ticket.meta.unanchored_criteria:
        return run((), UNANCHORED.format(ticket=tid))
    try:
        cases = load_cases(ctx.worktree.path, settings.acceptance_dir, tid) or ()
    except CaseError as exc:
        broken = f"{case_path(settings.acceptance_dir, tid)} is invalid: {exc}"
        return replace(run((), broken), status=GateStatus.ERROR)
    return run(cases, NOT_CHECKED.format(ticket=tid))

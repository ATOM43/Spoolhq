"""Acceptance cases in a run (T70).

Plan approval runs ``author_plan`` on ``cases_to_write``: the daemon in a background
``plan`` run, ``spool plan approve`` in the foreground. the planner's backend writes
each approved ticket's cases (``services.planner.author_cases``) and SpoolHQ commits them
to the default branch, so they can be read and edited before anything runs. Re-approving
re-writes a file only while it is exactly as SpoolHQ wrote it (``written_by_spoolhq``).
Before a generated ticket's worktree exists, ``prepare_cases`` makes sure its file is
there, writing it then if approval didn't. Items the pass declines are recorded in the
file and reported ``not_checked``; the ticket runs. Only a failed pass (the backend, or
an answer that never parsed) or an invalid file on main holds the ticket in
``awaiting_approval``; approving it (``release_held``) puts it back to ``ready``.
``acceptance_gate`` runs the cases after ``smoke``.
The implementer's diff may not touch anything under ``gates.acceptance_dir``
(``guards.edited_cases``). See ``docs/gates.md#acceptance``.
"""

import logging
import os
import sys
import threading
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from spoolhq.services.agents import AgentRunner
from spoolhq.services.gates import (
    GATE_OK,
    SMOKE,
    Case,
    CaseError,
    Declined,
    GateResult,
    GateRun,
    GateStatus,
    ItemAssertions,
    acceptance_summary,
    case_path,
    dump_cases,
    gate_env,
    load_cases,
    parse_case_file,
    run_acceptance,
    written_by_spoolhq,
)
from spoolhq.services.git import GitError, commit_file, run_git
from spoolhq.services.planner import Authored, author_cases
from spoolhq.services.planner.criteria import interface_commands, is_test_item
from spoolhq.services.projects import CONTEXT_FILE, Project
from spoolhq.services.runloop.model import Agents, RunContext, record_phase
from spoolhq.services.runs import EventKind, Run, RunLog, RunStatus, attempt_dir
from spoolhq.services.scheduler import apply_transition
from spoolhq.services.tickets import Ticket, TicketError, list_tickets

logger = logging.getLogger(__name__)

COMMIT_MESSAGE = "spool: {ticket} acceptance cases"
HELD = (
    "{ticket}'s acceptance cases couldn't be written: {reason}. Edit its Done when, or write "
    "{path} on {branch} yourself, then approve it to try again"
)
NOT_CHECKED = "not checked: {ticket} has no acceptance cases"
DECLINED = "left to the reviewer: Done when item {item}: {reason}"
UNANCHORED = "not checked: {ticket} carries unanchored_criteria, so no acceptance cases exist"


@dataclass(frozen=True)
class MainCases:
    """A ticket's case file on the default branch: its path and text, its cases and
    declined items or why they don't parse, and whether nobody edited it since SpoolHQ
    wrote it."""

    path: str
    text: str
    cases: tuple[Case, ...]
    error: str | None
    declined: tuple[Declined, ...] = ()
    written: bool = False


def main_cases(settings: Project, ticket_id: str) -> MainCases | None:
    """The ticket's case file as committed on the default branch; ``None`` without one."""
    path = case_path(settings.gates.acceptance_dir, ticket_id)
    shown = run_git(["show", f"{settings.default_branch}:{path}"], settings.repo_path)
    if shown.returncode != 0:
        return None
    written = written_by_spoolhq(shown.stdout)
    try:
        found = parse_case_file(shown.stdout, ticket_id)
    except CaseError as exc:
        return MainCases(path, shown.stdout, (), str(exc), written=written)
    cases, declined = tuple(found.cases), tuple(found.declined)
    return MainCases(path, shown.stdout, cases, None, declined, written)


def review_cases(
    worktree: Path, settings: Project, ticket_id: str
) -> tuple[frozenset[int], tuple[Case, ...], tuple[ItemAssertions, ...], frozenset[int]]:
    """The numbers of the "Done when" items the authoring pass declined, the cases, the
    items' assertions and the numbers of the items the block resolver changed
    (``gate_checked``'s last arguments, in its order), from the worktree's case file the
    acceptance gate ran; none without a readable file (the gate then reports not_checked
    itself)."""
    try:
        found = load_cases(worktree, settings.gates.acceptance_dir, ticket_id)
    except CaseError:
        found = None
    if found is None:
        return frozenset(), (), (), frozenset()
    declined = frozenset(d.item for d in found.declined)
    resolved = frozenset(entry.item for entry in found.resolved)
    return declined, tuple(found.cases), tuple(found.items), resolved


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
            counts[tid] = len(cases.cases)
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


_locks: dict[tuple[str, str], threading.Lock] = {}
_locks_mutex = threading.Lock()


def _ticket_lock(settings: Project, ticket_id: str) -> threading.Lock:
    """One authoring at a time per ticket: approval's background pass and a run starting
    the same ticket wait for each other, and the second finds the file written."""
    with _locks_mutex:
        return _locks.setdefault((str(settings.repo_path), ticket_id), threading.Lock())


def _spec(workspace: Path) -> str | None:
    try:
        return (workspace / CONTEXT_FILE).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


@dataclass(frozen=True)
class Ensured:
    """What ``ensure_cases`` did: ``authored`` when the pass ran, ``committed`` (a
    one-line summary) when a file went to main, ``error`` when nothing could."""

    authored: Authored | None = None
    committed: str | None = None
    error: str | None = None


def ensure_cases(
    settings: Project,
    workspace: Path,
    ticket: Ticket,
    runner: AgentRunner,
    home: Path,
    *,
    replace_text: str | None = None,
    cancel: threading.Event | None = None,
) -> Ensured:
    """Write and commit ``ticket``'s cases unless its file is on the default branch; with
    ``replace_text``, also replace a file that still reads exactly that."""
    with _ticket_lock(settings, ticket.id):
        found = main_cases(settings, ticket.id)
        if found is not None and (replace_text is None or found.text != replace_text):
            return Ensured()
        try:
            authored = author_cases(
                settings,
                ticket,
                runner,
                spec=_spec(workspace),
                home=home,
                cancel=cancel or threading.Event(),
            )
        except Exception as exc:  # noqa: BLE001 - any failure is reported, never a stuck run
            authored = Authored(error=f"the authoring pass failed: {exc}")
        if authored.error is not None:
            return Ensured(authored, error=authored.error)
        path = case_path(settings.gates.acceptance_dir, ticket.id)
        text = dump_cases(ticket.id, authored.cases, authored.declined, authored.items)
        data = text.encode("utf-8")
        message = COMMIT_MESSAGE.format(ticket=ticket.id)
        try:
            sha = commit_file(settings.repo_path, settings.default_branch, path, data, message)
        except GitError as exc:
            return Ensured(authored, error=f"cannot commit {ticket.id}'s acceptance cases: {exc}")
        declined = f", {len(authored.declined)} items declined" if authored.declined else ""
        text = f"{len(authored.cases)} cases{declined} committed to {settings.default_branch}"
        return Ensured(authored, committed=f"{text} ({(sha or '')[:7]})")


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
    Returns why the ticket can't run (it is then ``awaiting_approval`` or ``blocked``),
    else ``None``."""
    tid = ticket.id
    found = main_cases(settings, tid)
    if found is not None and found.error is not None:
        why = f"{found.path} on {settings.default_branch} is invalid ({found.error})"
        reason = _hold(settings, run_log, run, ticket, why)
        apply_transition(settings.name, tid, "awaiting_approval", projects_dir=projects_dir)
        return reason
    if found is not None or not wants_cases(ticket):
        return None
    record_phase(run_log, run.id, "acceptance", f"{tid} · acceptance · writing cases")
    runner = (agents.planner or agents.implementer) if agents else None
    runner = runner or settings.agents.runner_for("planner")
    ensured = ensure_cases(settings, workspace, ticket, runner, home)
    if (authored := ensured.authored) is not None:
        usage = {"input_tokens": authored.input_tokens, "output_tokens": authored.output_tokens}
        run_log.append_event(
            run.id,
            EventKind.LOG,
            {"message": "acceptance authoring", **usage, "cost": authored.cost_micro_usd},
        )
    if ensured.committed is not None:
        record_phase(run_log, run.id, "acceptance", f"{tid} · acceptance · {ensured.committed}")
    if ensured.error is None:
        return None
    if authored is not None and authored.error is None:  # written, but the commit failed
        run_log.set_run_status(run.id, RunStatus.BLOCKED, ensured.error)
        apply_transition(settings.name, tid, "blocked", projects_dir=projects_dir)
        return ensured.error
    reason = _hold(settings, run_log, run, ticket, ensured.error)
    apply_transition(settings.name, tid, "awaiting_approval", projects_dir=projects_dir)
    return reason


@dataclass
class PlanCases:
    """What ``author_plan`` did, for the run log: how many tickets it wrote cases for and
    how many failed, and the usage."""

    written: int = 0
    failed: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_micro_usd: int | None = None

    def summary(self, total: int) -> str:
        """One line for the run's reason or the CLI."""
        line = f"acceptance cases written for {self.written} of {total} tickets"
        if self.failed:
            line += f"; {self.failed} failed and get another try when they run"
        return line


def cases_to_write(project: str, approved: Collection[str], *, projects_dir: Path) -> list[Ticket]:
    """The approved tickets whose cases approval writes, in the app and the CLI alike."""
    try:
        listing = list_tickets(project, projects_dir=projects_dir)
    except TicketError:
        return []
    return [t for t in listing.tickets if t.id in approved and wants_cases(t)]


def author_plan(
    settings: Project,
    workspace: Path,
    tickets: Sequence[Ticket],
    runner: AgentRunner,
    home: Path,
    *,
    cancel: threading.Event,
    report: Callable[[str], None],
) -> PlanCases:
    """At plan approval: write and commit the cases of every ticket in ``tickets`` that
    wants them. A file is replaced only if SpoolHQ wrote it and nobody edited it since;
    a ticket that fails here gets another try when it first runs. ``report`` gets one
    line per ticket."""
    done = PlanCases()
    for ticket in tickets:
        if cancel.is_set():
            report("acceptance · cancelled")
            break
        if not wants_cases(ticket):
            continue
        found = main_cases(settings, ticket.id)
        if found is not None and not found.written:
            report(f"{ticket.id} · acceptance · kept {found.path}: edited since SpoolHQ wrote it")
            continue
        replace_text = found.text if found is not None else None
        ensured = ensure_cases(
            settings, workspace, ticket, runner, home, replace_text=replace_text, cancel=cancel
        )
        if (authored := ensured.authored) is not None:
            done.input_tokens += authored.input_tokens
            done.output_tokens += authored.output_tokens
            if authored.cost_micro_usd is not None:
                done.cost_micro_usd = (done.cost_micro_usd or 0) + authored.cost_micro_usd
        done.failed += ensured.error is not None
        done.written += ensured.committed is not None
        what = ensured.error or ensured.committed or "already on main"
        report(f"{ticket.id} · acceptance · {what}")
    return done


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
            exact=interface_commands(ctx.ticket).exact,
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
        found = load_cases(ctx.worktree.path, settings.acceptance_dir, tid)
    except CaseError as exc:
        broken = f"{case_path(settings.acceptance_dir, tid)} is invalid: {exc}"
        return replace(run((), broken), status=GateStatus.ERROR)
    if found is None:
        return run((), NOT_CHECKED.format(ticket=tid))
    declined = "\n".join(DECLINED.format(item=d.item, reason=d.reason) for d in found.declined)
    if found.cases:  # the declined items still show in the gate's own output
        return run(tuple(found.cases), declined)
    if not declined:
        return run((), NOT_CHECKED.format(ticket=tid))
    return replace(run((), declined), command=acceptance_summary(0, len(found.declined)))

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
``awaiting_approval``; approving it (``approval.release_held``) puts it back to ``ready``.
``acceptance_gate`` runs the cases after ``smoke``. A case the rules in
``planner/case_rules.py`` refuse is withdrawn for the run (``withdraw``, T94): it doesn't
run, its item goes to the reviewer, and the file stays as it is.
The implementer's diff may not touch anything under ``gates.acceptance_dir``
(``guards.edited_cases``). See ``docs/gates.md#acceptance``.
"""

import hashlib
import logging
import threading
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from spoolhq.services.agents import AgentRunner
from spoolhq.services.gates import (
    Case,
    CaseError,
    CaseFile,
    Declined,
    ItemAssertions,
    Resolved,
    case_path,
    dump_cases,
    load_cases,
    parse_case_file,
    written_by_spoolhq,
)
from spoolhq.services.git import GitError, commit_files, commit_on, run_git
from spoolhq.services.planner import Authored, author_cases, case_refusal
from spoolhq.services.planner.criteria import is_test_item
from spoolhq.services.projects import Project, SpecNotConfirmed, plan_in, run_data_dir
from spoolhq.services.runloop import outage
from spoolhq.services.runloop.model import Agents, record_phase
from spoolhq.services.runloop.resolver_answer import apply_resolved
from spoolhq.services.runloop.withdrawals import Withdrawn, record_withdrawn
from spoolhq.services.runs import EventKind, Run, RunLog, RunStatus
from spoolhq.services.runs.db import STATE_DIR
from spoolhq.services.scheduler import apply_transition
from spoolhq.services.stack import read_setup
from spoolhq.services.tickets import Ticket, TicketError, brief_text, list_tickets

logger = logging.getLogger(__name__)

COMMIT_MESSAGE = "spool: {ticket} acceptance cases"
NOT_COMMITTED = "cannot commit {ticket}'s acceptance cases: {error}"
HELD = (
    "{ticket}'s acceptance cases couldn't be written: {reason}. Edit its Done when, or write "
    "{path} on {branch} yourself, then approve it to try again"
)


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
    resolved: tuple[Resolved, ...] = ()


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
    return MainCases(path, shown.stdout, cases, None, declined, written, tuple(found.resolved))


def start_command(settings: Project) -> str | None:
    return settings.gates.acceptance.start or settings.commands.start


def withdraw(
    settings: Project, ticket: Ticket, cases: Iterable[Case], *, written: bool
) -> tuple[tuple[Case, ...], tuple[Withdrawn, ...]]:
    """``cases`` split into those that may run and those a case rule refuses. In a file a
    person edited (not ``written``) only a case no correct work can pass is withdrawn: they
    may have had a reason for the rest."""
    commands = list(settings.commands.for_implementer().values())
    has_start = bool(start_command(settings))
    kept: list[Case] = []
    withdrawn: list[Withdrawn] = []
    for case in cases:
        refusal = case_refusal(case, ticket, commands=commands, has_start=has_start)
        if refusal is None or not (written or refusal.impossible):
            kept.append(case)
        else:
            withdrawn.append(
                Withdrawn.of(case.name, case.item, refusal.reason, user_edited=not written)
            )
    return tuple(kept), tuple(withdrawn)


def main_withdrawn(settings: Project, ticket: Ticket, found: MainCases) -> tuple[Withdrawn, ...]:
    """The cases of the file on the default branch that won't run."""
    judged = replace(ticket, body=apply_resolved(ticket.text, found.resolved))
    return withdraw(settings, judged, found.cases, written=found.written)[1]


def worktree_cases(
    worktree: Path, settings: Project, ticket: Ticket
) -> tuple[CaseFile, tuple[Case, ...], tuple[Withdrawn, ...]] | None:
    """The worktree's case file, its cases that may run and the withdrawn ones; ``None``
    without a file, CaseError for an invalid one. ``ticket`` is the one as judged."""
    folder = settings.gates.acceptance_dir
    found = load_cases(worktree, folder, ticket.id)
    if found is None:
        return None
    text = (worktree / case_path(folder, ticket.id)).read_text(encoding="utf-8", errors="replace")
    return found, *withdraw(settings, ticket, found.cases, written=written_by_spoolhq(text))


def review_cases(
    worktree: Path, settings: Project, ticket: Ticket
) -> tuple[frozenset[int], tuple[Case, ...], tuple[ItemAssertions, ...], frozenset[int]]:
    """The numbers of the "Done when" items the authoring pass declined or a withdrawal left
    with neither a case nor ``gate_asserts``, the cases that ran, the items' assertions and
    the numbers of the items the block resolver changed
    (``gate_checked``'s last arguments, in its order), from the worktree's case file the
    acceptance gate ran; none without a readable file (the gate then reports not_checked
    itself)."""
    try:
        loaded = worktree_cases(worktree, settings, ticket)
    except CaseError:
        loaded = None
    if loaded is None:
        return frozenset(), (), (), frozenset()
    found, kept, withdrawn = loaded
    proved = {case.item for case in kept} | {e.item for e in found.items if e.gate_asserts}
    declined = {d.item for d in found.declined} | ({w.item for w in withdrawn} - proved)
    resolved = frozenset(entry.item for entry in found.resolved)
    return frozenset(declined), kept, tuple(found.items), resolved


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


def _wanted(workspace: Path, ticket: Ticket) -> bool:
    """``wants_cases``, but none for the ticket that sets a new stack up: before it there is
    nothing a case could run."""
    setup = read_setup(workspace)
    return wants_cases(ticket) and (setup is None or setup.ticket != ticket.id)


def needs_authoring(settings: Project, workspace: Path, ticket: Ticket) -> bool:
    """Whether starting ``ticket`` runs the authoring pass first (an agent: not quick)."""
    return _wanted(workspace, ticket) and main_cases(settings, ticket.id) is None


def _hold(settings: Project, run_log: RunLog, run: Run, ticket: Ticket, why: str) -> str:
    path = case_path(settings.gates.acceptance_dir, ticket.id)
    reason = HELD.format(ticket=ticket.id, reason=why, path=path, branch=settings.default_branch)
    record_phase(run_log, run.id, "acceptance", f"{ticket.id} · acceptance · {why}")
    run_log.set_run_status(run.id, RunStatus.AWAITING_APPROVAL, reason)
    return reason


def _block(settings: Project, run_log: RunLog, run: Run, error: str, *, projects_dir: Path) -> str:
    run_log.set_run_status(run.id, RunStatus.BLOCKED, error)
    apply_transition(settings.name, run.ticket_id, "blocked", projects_dir=projects_dir)
    return error


_locks: dict[tuple[str, str], threading.Lock] = {}
_locks_mutex = threading.Lock()


def _ticket_lock(settings: Project, ticket_id: str) -> threading.Lock:
    """One authoring at a time per ticket: approval's background pass and a run starting
    the same ticket wait for each other, and the second finds the file written."""
    with _locks_mutex:
        return _locks.setdefault((str(settings.repo_path), ticket_id), threading.Lock())


def _spec(workspace: Path) -> str | None:
    try:
        return plan_in(workspace).spec_text()
    except (OSError, UnicodeDecodeError, SpecNotConfirmed):
        return None


@dataclass(frozen=True)
class Ensured:
    """What ``ensure_cases`` did: ``authored`` when the pass ran, ``committed`` (a
    one-line summary) when a file went to main, ``error`` when nothing could, and then
    ``away`` when the network was to blame."""

    authored: Authored | None = None
    committed: str | None = None
    error: str | None = None
    away: outage.OutageError | None = None


def _kept_file(workspace: Path, run: Run, ticket: Ticket) -> Path:
    """Where a run's cases wait while an outage keeps them off main. A ticket that was edited
    meanwhile gets new ones."""
    text = hashlib.sha256(ticket.text.encode("utf-8")).hexdigest()[:12]
    return workspace / STATE_DIR / "cases" / f"{run.id}-{text}.yaml"


def _read_kept(path: Path, ticket_id: str) -> Authored | None:
    try:
        found = parse_case_file(path.read_text(encoding="utf-8"), ticket_id)
    except (OSError, UnicodeDecodeError, CaseError):
        return None
    return Authored(tuple(found.cases), tuple(found.declined), tuple(found.items))


def ensure_cases(
    settings: Project,
    workspace: Path,
    ticket: Ticket,
    runner: AgentRunner,
    home: Path,
    *,
    replace_text: str | None = None,
    cancel: threading.Event | None = None,
    kept: Path | None = None,
) -> Ensured:
    """Write and commit ``ticket``'s cases unless its file is on the default branch; with
    ``replace_text``, also replace a file that still reads exactly that. With ``git.remote``
    the commit is pushed first. A run waits for the network (``Ensured.away``), with the cases
    in ``kept`` until they are committed; without it a failure is only an error."""
    repo, branch, remote = settings.repo_path, settings.default_branch, settings.git.remote

    def is_there() -> bool:
        found = main_cases(settings, ticket.id)
        return found is not None and (replace_text is None or found.text != replace_text)

    with _ticket_lock(settings, ticket.id):
        if is_there():
            return Ensured()
        authored = _read_kept(kept, ticket.id) if kept is not None else None
        try:
            authored = authored or author_cases(
                settings,
                ticket,
                runner,
                spec=_spec(workspace),
                feature=brief_text(plan_in(workspace), ticket.meta.feature),
                home=home,
                cancel=cancel or threading.Event(),
            )
        except Exception as exc:  # noqa: BLE001 - any failure is reported, never a stuck run
            authored = Authored(error=f"the authoring pass failed: {exc}")
        if authored.error is not None:
            ask = kept is not None and authored.errored
            away = outage.provider_lost(runner, authored.error) if ask else None
            return Ensured(authored, error=authored.error, away=away)
        path = case_path(settings.gates.acceptance_dir, ticket.id)
        text = dump_cases(ticket.id, authored.cases, authored.declined, authored.items)
        files = {path: text.encode("utf-8")}
        message, what = COMMIT_MESSAGE.format(ticket=ticket.id), f"{ticket.id}'s acceptance cases"
        arrived = False

        def commit(base: str | None) -> str | None:
            nonlocal arrived
            if arrived := is_there():  # with a fetch, or by hand meanwhile
                return None
            return commit_files(repo, branch, files, message, base=base, remote=remote, what=what)

        try:
            sha = _landing(settings, commit, what, waits=kept is not None)
        except outage.OutageError as exc:
            assert kept is not None  # noqa: S101 - only a run waits
            kept.parent.mkdir(exist_ok=True)
            kept.write_text(text, encoding="utf-8", newline="\n")
            error = NOT_COMMITTED.format(ticket=ticket.id, error=exc.error)
            return Ensured(authored, error=error, away=exc.saying(error))
        except GitError as exc:
            return Ensured(authored, error=NOT_COMMITTED.format(ticket=ticket.id, error=exc))
        if kept is not None:
            kept.unlink(missing_ok=True)
        if arrived:
            return Ensured(authored)
        declined = f", {len(authored.declined)} items declined" if authored.declined else ""
        text = f"{len(authored.cases)} cases{declined} committed to {settings.default_branch}"
        return Ensured(authored, committed=f"{text} ({(sha or '')[:7]})")


def _landing[T](
    settings: Project, commit: Callable[[str | None], T], what: str, *, waits: bool
) -> T:
    """``commit_on`` the default branch; for a run that ``waits``, OutageError while GitHub is
    away."""
    repo, branch, remote = settings.repo_path, settings.default_branch, settings.git.remote

    def land() -> T:
        return commit_on(repo, branch, remote, commit, what)

    return outage.reach(remote, land) if waits and remote is not None else land()


def _behind(settings: Project, *, waits: bool = False) -> str | None:
    """With ``git.remote``, bring the default branch up to date before an agent writes cases:
    they may be there already, pushed by another machine or just before a crash. The error
    when that fails, since nothing could be committed then either."""
    if settings.git.remote is not None:
        try:  # commits nothing; tried again when another ticket's cases land meanwhile
            _landing(settings, lambda _base: None, "acceptance cases", waits=waits)
        except GitError as exc:
            return str(exc)
    return None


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
    written by the planner's runner (``agents``' when given, built only if needed), and
    record the cases there that are withdrawn (a file just written holds none).
    Returns why the ticket can't run (it is then ``awaiting_approval`` or ``blocked``),
    else ``None``. OutageError, with nothing recorded, when the network is to blame."""
    tid = ticket.id
    found = main_cases(settings, tid)
    wanted = _wanted(workspace, ticket)
    if found is None and wanted:
        try:
            behind = _behind(settings, waits=True)
        except outage.OutageError as exc:
            raise exc.saying(NOT_COMMITTED.format(ticket=tid, error=exc.error)) from exc
        if behind is not None:
            error = NOT_COMMITTED.format(ticket=tid, error=behind)
            return _block(settings, run_log, run, error, projects_dir=projects_dir)
        outage.over(run_log, run.id, "github")
        found = main_cases(settings, tid)
    if found is not None and found.error is not None:
        why = f"{found.path} on {settings.default_branch} is invalid ({found.error})"
        reason = _hold(settings, run_log, run, ticket, why)
        apply_transition(settings.name, tid, "awaiting_approval", projects_dir=projects_dir)
        return reason
    if found is not None:
        record_withdrawn(run_log, run.id, tid, main_withdrawn(settings, ticket, found))
        return None
    if not wanted:
        return None
    record_phase(run_log, run.id, "acceptance", f"{tid} · acceptance · writing cases")
    runner = (agents.planner or agents.implementer) if agents else None
    runner = runner or settings.agents.runner_for("planner")
    kept = _kept_file(workspace, run, ticket)
    ensured = ensure_cases(settings, workspace, ticket, runner, home, kept=kept)
    if (authored := ensured.authored) is not None:
        kinds = ("input_tokens", "output_tokens", "cache_read_tokens")
        usage = {kind: getattr(authored, kind) for kind in kinds}
        run_log.append_event(
            run.id,
            EventKind.LOG,
            {"message": "acceptance authoring", **usage, "cost": authored.cost_micro_usd},
        )
        if authored.error is None:
            outage.over(run_log, run.id, "agent")
    if ensured.away is not None:
        raise ensured.away
    if ensured.committed is not None:
        record_phase(run_log, run.id, "acceptance", f"{tid} · acceptance · {ensured.committed}")
    if ensured.error is None:
        return None
    if authored is not None and authored.error is None:  # written, but the commit failed
        return _block(settings, run_log, run, ensured.error, projects_dir=projects_dir)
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
    cache_read_tokens: int = 0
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
    workspace = run_data_dir(project, projects_dir)
    return [t for t in listing.tickets if t.id in approved and _wanted(workspace, t)]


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
    behind = _behind(settings) if any(_wanted(workspace, t) for t in tickets) else None
    for ticket in tickets:
        if cancel.is_set():
            report("acceptance · cancelled")
            break
        if not _wanted(workspace, ticket):
            continue
        if behind is not None:
            done.failed += 1
            error = NOT_COMMITTED.format(ticket=ticket.id, error=behind)
            report(f"{ticket.id} · acceptance · {error}")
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
            done.cache_read_tokens += authored.cache_read_tokens
            done.output_tokens += authored.output_tokens
            if authored.cost_micro_usd is not None:
                done.cost_micro_usd = (done.cost_micro_usd or 0) + authored.cost_micro_usd
        done.failed += ensured.error is not None
        done.written += ensured.committed is not None
        what = ensured.error or ensured.committed or "already on main"
        report(f"{ticket.id} · acceptance · {what}")
    return done

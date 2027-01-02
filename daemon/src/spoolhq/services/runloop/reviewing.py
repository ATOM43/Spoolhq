"""What a run hands its reviewer: the ticket, the committed change, what the gates said, the
spec and the product around it. Never the implementer's account of its work (139)."""

import sqlite3
from typing import Any

from spoolhq.services.gates import UI_SHELL, GateRun, gate_checked
from spoolhq.services.git import CommitFiles, GitError, run_git
from spoolhq.services.projects import plan_in, spec_text
from spoolhq.services.review import BugProofView, GateLine, ReviewInputs
from spoolhq.services.runloop import bug_proof
from spoolhq.services.runloop.acceptance import review_cases
from spoolhq.services.runloop.cargo_lock import PUT_BACK
from spoolhq.services.runloop.failing import shown
from spoolhq.services.runloop.guards import merge_base, off_limits, reviewed_change
from spoolhq.services.runloop.lock_commits import is_lockfile
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.pages import page_markers
from spoolhq.services.runloop.product import asked_before, product_view
from spoolhq.services.runloop.prompting import code_map
from spoolhq.services.runloop.quality import offered_report
from spoolhq.services.runloop.resolutions import ALL
from spoolhq.services.runloop.screens import ticket_ui
from spoolhq.services.runloop.setup import setup_of
from spoolhq.services.runs import EventKind, RunLogError
from spoolhq.services.tickets import brief_text


def _git(ctx: RunContext, *args: str) -> str:
    return run_git(args, ctx.worktree.path).check().stdout


def _lock_records(ctx: RunContext) -> list[dict[str, Any]]:
    """This ticket's lock records, over all its runs. From the events: the attempt keeps
    only its last record, and recovering an install writes more than one."""
    runs = ctx.run_log.list_runs(ticket_id=ctx.ticket_id, limit=ALL)
    events = [e for run in runs for e in ctx.run_log.events_since(0, run_id=run.id, limit=ALL)]
    return [e.payload for e in events if e.kind is EventKind.ATTEMPT_LOCK]


def _undone(ctx: RunContext) -> dict[str, set[str]]:
    """Path -> the commits whose change to it SpoolHQ put back (``cargo_lock.put_back``)."""
    found: dict[str, set[str]] = {}
    for record in _lock_records(ctx):
        if record.get("status") == PUT_BACK:
            for path in record["files"]:
                found.setdefault(path, set()).update(record["undone"])
    return found


def _touched(ctx: RunContext, commits: list[str]) -> set[str]:
    """The files ``commits`` change; a merge counts as in ``edited_lockfiles``, a rename
    counts both names."""
    if not commits:  # git log would show HEAD
        return set()
    shown = ("--no-walk", "-c", "--no-renames", "--format=", "--name-only", "-z")
    out = _git(ctx, "log", *shown, *commits, "--")
    return {path.strip("\n") for path in out.split("\0")}


def spoolhq_lockfiles(ctx: RunContext, files: tuple[str, ...]) -> tuple[str, ...]:
    """Those of ``files`` that are lockfiles only SpoolHQ changed on this branch: every commit
    since the merge base that touches one is in a lock record, or SpoolHQ put back what it did
    to that file. By hash, since an agent could
    set an author's name. Empty when anything can't be read."""
    locks = [path for path in files if is_lockfile(path)]
    if not locks:
        return ()
    try:
        recorded = {sha for record in _lock_records(ctx) if (sha := record.get("commit"))}
        undone = _undone(ctx)
        branch = _git(ctx, "rev-list", "--first-parent", f"{merge_base(ctx)}..HEAD").split()
        ours = _touched(ctx, [sha for sha in branch if sha in recorded])
        agents = [sha for sha in branch if sha not in recorded]
        theirs = {
            path
            for path in locks
            if path in _touched(ctx, [sha for sha in agents if sha not in undone.get(path, ())])
        }
    except (GitError, RunLogError, sqlite3.Error):
        return ()
    return tuple(path for path in locks if path in ours and path not in theirs)


def _bug_proof(ctx: RunContext, gate_run: GateRun) -> BugProofView | None:
    """With the run note only when no test was changed: then the reason may stand only there."""
    if (proof := gate_run.bug_proof) is None:
        return None
    note = None if proof.put else ctx.run.progress_note
    reason, tests = bug_proof.reason(proof), tuple(shown(name) for name in proof.tests)
    return BugProofView(proof.status.value, reason, tests, proof.output, note)


def review_inputs(ctx: RunContext, gate_run: GateRun) -> ReviewInputs:
    items = [(item.text, item.check) for item in ctx.ticket.done_when]
    found = review_cases(ctx.worktree.path, ctx.project, ctx.ticket)
    diff, files = reviewed_change(ctx)
    base = merge_base(ctx)
    markers = page_markers(ctx.project, ctx.ticket)
    # Where no page is ever checked, the reviewer isn't told about the gate at all.
    shown = [r for r in gate_run.results if markers or r.name != UI_SHELL]
    return ReviewInputs(
        ticket_id=ctx.ticket_id,
        title=ctx.ticket.meta.title,
        body=ctx.ticket.body,
        done_when=tuple(text for text, _ in items),
        gate_checked=gate_checked(items, ctx.project.commands.model_dump(), gate_run, *found),
        diff=diff,
        changed_files=files,
        existing_setup=(setup := setup_of(ctx)) is not None and setup.existing,
        spoolhq_files=spoolhq_lockfiles(ctx, files),
        gate_summary=tuple(GateLine(r.name, r.command, r.status.value) for r in shown),
        worktree=ctx.worktree.path,
        notes_home=ctx.notes_home,
        coverage_report=offered_report(ctx, files),
        spec=spec_text(ctx.project.name, projects_dir=ctx.projects_dir),
        feature=brief_text(plan_in(ctx.workspace), ctx.ticket.meta.feature),
        ui=ticket_ui(ctx.project, ctx.projects_dir, ctx.ticket)[0],
        markers=markers,
        bug_proof=_bug_proof(ctx, gate_run),
        page_notes=tuple(note for result in shown for note in result.notes),
        product=product_view(
            ctx.project,
            ctx.projects_dir,
            ctx.worktree.path,
            base=base,
            changed=files,
            home=ctx.notes_home,
            code_map=code_map(ctx),
        ),
        off_limits=off_limits(CommitFiles(ctx.worktree.path, base), ctx.project, ctx.notes_home),
        test_paths=tuple(ctx.project.gates.test_paths),
        asked_before=asked_before(ctx.run_log, ctx.ticket_id),
    )

"""The merge policy in a run: the decision on the squash diff, and local approval.

``decide`` runs during integration, after the merge-in of main and the diff guards, on
the staged squash: it gathers the policy's inputs, records the decision (event
``policy.decision`` and the run row) and returns the delivery mode. Without a remote, a
ticket that needs a person waits in ``awaiting_approval`` with its worktree;
``approve`` integrates it and ``reject`` starts a ``pr_changes`` attempt with the
user's note. Like ``polling.py``, the requests use the run loop's own helpers. See
``docs/merge-policy.md``.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from spoolhq.services.git import staged_changes
from spoolhq.services.projects import Project
from spoolhq.services.runloop import delivered, inputs, kept, roles
from spoolhq.services.runloop.dependencies import added_dependencies
from spoolhq.services.runloop.lock import refuse_deleted
from spoolhq.services.runloop.locking import approved_names, unapproved
from spoolhq.services.runloop.model import (
    NotBlockedError,
    RunActiveError,
    RunContext,
    RunLoopError,
    record_phase,
    user_errors,
)
from spoolhq.services.runloop.policy import (
    DeliveryMode,
    as_record,
    delivery_mode,
    evaluate,
    listed,
    waive,
)
from spoolhq.services.runloop.queue import drop
from spoolhq.services.runloop.resolutions import resolver_changes
from spoolhq.services.runloop.retries import record_unblock
from spoolhq.services.runloop.setup import PLAN, exempt_paths
from spoolhq.services.runloop.unverified import unverified_items
from spoolhq.services.runs import (
    REJECTED_BY_USER,
    UNBLOCK_QUEUE,
    UNBLOCKED_BY_USER,
    ArtifactName,
    Attempt,
    AttemptKind,
    AttemptStatus,
    EventKind,
    Run,
    RunLog,
    RunStatus,
    attempt_files,
    record_lock,
    record_policy,
)
from spoolhq.services.scheduler import apply_transition
from spoolhq.services.tickets import load_ticket

if TYPE_CHECKING:
    from spoolhq.services.runloop.loop import RunLoop

NOTE_REQUIRED = "say what should change with --note"


def release_held(run_log: RunLog, run: Run, settings: Project, *, projects_dir: Path) -> Run:
    """Approve a ticket the authoring pass held (it has no attempts): back to ``ready``, so
    the next run writes its cases again, or uses the file the user committed."""
    record_phase(run_log, run.id, "released", f"{run.ticket_id} · released for another try")
    apply_transition(settings.name, run.ticket_id, "ready", projects_dir=projects_dir)
    return run_log.set_run_status(run.id, RunStatus.CANCELLED, "approved: back to ready")


def read_artifact(ctx: RunContext, attempt: Attempt, name: ArtifactName) -> dict[str, Any]:
    path = attempt_files(ctx.workspace, attempt).get(name.value)
    data = json.loads(path.read_text(encoding="utf-8")) if path is not None else {}
    return data if isinstance(data, dict) else {}


def _user_approved(run_log: RunLog, run: Run, attempt: Attempt) -> bool:
    events = run_log.events_since(0, run_id=run.id, limit=100_000)
    return any(
        e.kind is EventKind.LOG and e.payload.get("approved_attempt") == attempt.id for e in events
    )


def decide(ctx: RunContext, main_sha: str) -> DeliveryMode:
    """Evaluate the policy on the staged squash against ``main_sha`` and record it.

    After ``spool run approve`` of this attempt, hold mode no longer applies and a
    local approval becomes ``direct``: the person has decided."""
    project, attempt = ctx.project, ctx.run_log.list_attempts(ctx.run.id)[-1]
    approved = _user_approved(ctx.run_log, ctx.run, attempt)
    summary = None
    if attempt.status is AttemptStatus.NEEDS_HUMAN:
        summary = str(read_artifact(ctx, attempt, ArtifactName.REVIEW).get("summary") or "")
    changes = staged_changes(ctx.worktree.path, main_sha)
    added: list[str] = []
    left, waiting = unapproved(ctx) or (None, set[str]())  # only a setup ticket has any to ask
    if project.merge_policy.new_dependencies == "approve":
        if left is None:
            approved_before = approved_names(ctx)  # asked before locking (T97): not twice
            left = added_dependencies(ctx.worktree.path, main_sha, changes)
            left = [name for name in left if name not in approved_before]
        added = left
    exempt = exempt_paths(ctx, main_sha, changes, waiting)
    decision = evaluate(
        review_required=ctx.ticket.meta.review_required,
        changes=changes,
        max_diff_lines=project.merge_policy.max_diff_lines,
        protected=project.merge_policy.protected(),
        reviewer_summary=summary,
        hold=project.run.integration == "hold" and not approved,
        new_dependencies=added,
        unanchored=project.run.unattended and ctx.ticket.meta.unanchored_criteria,
        resolver=resolver_changes(ctx.run_log, ctx.ticket_id),
        unverified=[item.index for item in unverified_items([attempt])],
        exempt=exempt,
    )
    extra: dict[str, Any] = {}
    if exempt:
        extra["waived"] = [{"rule": "protected_paths", "detail": listed(exempt), "by": PLAN}]
        text = f"protected_paths ({listed(exempt)}) granted by the approved plan"
        ctx.phase("policy", f"{ctx.ticket_id} · {text}")
    if project.run.unattended:
        decision, waived = waive(decision, project.run.unattended_allow)
        for hit in waived:
            extra.setdefault("waived", []).append(hit)
            how = "unattended mode" if hit["by"] == "unattended" else "run.unattended_allow"
            text = f"{hit['rule']} ({hit['detail']}) granted by {how}"
            ctx.phase("policy", f"{ctx.ticket_id} · unattended · {text}")
    mode = delivery_mode(decision, project.git.remote is not None)
    if approved:
        mode = "direct" if mode == "approval" else mode
        extra["approved_by_user"] = True
    ctx.run = record_policy(ctx.run_log, ctx.run.id, as_record(decision, mode, **extra))
    return mode


def approval_message(ctx: RunContext, describe: str) -> str:
    project, tid = ctx.project.name, ctx.ticket_id
    return (
        f"{describe}; approve with `spool run approve {project} {tid}` or reject with "
        f'`spool run reject {project} {tid} --note "..."` — worktree kept at {ctx.worktree.path}'
    )


def _waiting(loop: "RunLoop", run_log: RunLog, project: str, ticket_id: str) -> Run:
    """The ticket's latest run, which must wait in ``awaiting_approval`` without a PR."""
    with user_errors():
        ticket = load_ticket(project, ticket_id, projects_dir=loop.projects_dir)
        runs = run_log.list_runs(ticket_id=ticket_id, limit=1)
    latest, status = runs[0] if runs else None, ticket.meta.status
    if status != "awaiting_approval" or latest is None or latest.status != status:
        raise RunLoopError(f"{ticket_id} is {status}, not awaiting approval")
    if latest.pr_number is not None:
        raise RunLoopError(f"{ticket_id} waits on PR #{latest.pr_number}: {latest.pr_url}")
    return latest


def approve(loop: "RunLoop", project: str, ticket_id: str) -> Run:
    """Integrate a ticket waiting in ``awaiting_approval``: one the policy held for a
    person (that approval is recorded), or one held by a dirty main checkout or an
    interrupted integration (then the policy runs again as usual). A ticket the
    acceptance authoring pass held never ran: it goes back to ``ready``. One held for new
    dependencies before locking (T97) continues with a ``lock`` attempt."""
    settings, workspace, run_log = loop._project(project)
    with loop._mutex:
        loop._check_free(project)
        latest = _waiting(loop, run_log, project, ticket_id)
        attempts = run_log.list_attempts(latest.id)
        if not attempts:  # held by the acceptance authoring pass
            return release_held(run_log, latest, settings, projects_dir=loop.projects_dir)
        held = attempts[-1]
        settings = loop._project(project, to_run=True)[0]
        if (held.lock or {}).get("status") == "awaiting_approval":  # before locking (T97)
            record_lock(
                run_log, held, {**(held.lock or {}), "status": "approved", "approved_by": "user"}
            )
            payload = {
                "message": "new dependencies approved by the user",
                "approved_dependencies": held.id,
            }
            run_log.append_event(latest.id, EventKind.LOG, payload)
            return loop._continue(settings, workspace, run_log, latest, None, AttemptKind.LOCK)
        if latest.policy is not None and latest.policy.get("mode") == "approval":
            attempt = run_log.list_attempts(latest.id)[-1]
            payload = {"message": "approved by the user", "approved_attempt": attempt.id}
            run_log.append_event(latest.id, EventKind.LOG, payload)
        return loop._continue(settings, workspace, run_log, latest, None)


def reject(loop: "RunLoop", project: str, ticket_id: str, note: str) -> Run:
    """Send a waiting ticket back to the implementer: a ``pr_changes`` attempt with
    ``note`` as the user's note, then gates, reviewer and policy again."""
    if not note.strip():
        raise RunLoopError(NOTE_REQUIRED)
    settings, workspace, run_log = loop._project(project, to_run=True)
    roles.check(loop, settings)
    with loop._mutex:
        loop._check_free(project)
        latest = _waiting(loop, run_log, project, ticket_id)
        payload = {"message": REJECTED_BY_USER, "user_note": note.strip()}
        run_log.append_event(latest.id, EventKind.LOG, payload)
        return loop._continue(settings, workspace, run_log, latest, None, AttemptKind.PR_CHANGES)


def unblock(
    loop: "RunLoop", project: str, ticket_id: str, note: str, reset_retries: bool = True
) -> Run:
    """Continue a blocked ticket's latest run in its kept worktree: a ``pr_changes``
    attempt with ``note`` as the user's note, then gates, reviewer and policy again.
    ``reset_retries`` gives the run its full gate and review retries again. A run that never
    started, for files its ticket reads, starts from the beginning (``inputs.unblock``)."""
    if not note.strip():
        raise RunLoopError(NOTE_REQUIRED)
    settings, workspace, run_log = loop._project(project, to_run=True)
    roles.check(loop, settings)
    behind = delivered.before_start(settings)  # waits for the network: not under the lock
    with loop._mutex:
        loop._check_free(project)
        with user_errors():
            status = load_ticket(project, ticket_id, projects_dir=loop.projects_dir).meta.status
            runs = run_log.list_runs(ticket_id=ticket_id, limit=1)
        if status != "blocked" or not runs or runs[0].status is not RunStatus.BLOCKED:
            raise NotBlockedError(f"{ticket_id} is {status}, not blocked")
        with user_errors():
            fresh = inputs.never_started(loop, settings, run_log, runs[0])
        if fresh:
            return inputs.unblock(loop, settings, workspace, run_log, runs[0], note.strip(), behind)
        said = {"user_note": note.strip(), UNBLOCK_QUEUE: None}  # not again from the queue
        record_unblock(run_log, runs[0].id, UNBLOCKED_BY_USER, said, reset=reset_retries)
        return loop._continue(settings, workspace, run_log, runs[0], None, AttemptKind.PR_CHANGES)


def discard(loop: "RunLoop", project: str, ticket_id: str) -> None:
    """Remove the worktree of an interrupted or blocked ticket; ticket back to ``ready``."""
    settings, _, run_log = loop._project(project)
    with loop._mutex:
        refuse_deleted(loop._registry, project, loop.projects_dir)
        active = loop._active.get(project)
        if active is not None and active.ticket_id == ticket_id:
            raise RunActiveError(
                f"{ticket_id} has an active run (run {active.run_id}); "
                "cancel it with `spool run cancel`"
            )
        with user_errors():
            ticket = load_ticket(project, ticket_id, projects_dir=loop.projects_dir)
            runs = run_log.list_runs(ticket_id=ticket_id, limit=1)
            status = ticket.meta.status
            interrupted = bool(runs) and runs[0].status is RunStatus.INTERRUPTED
            if not (status == "blocked" or (status == "running" and interrupted)):
                raise RunLoopError(
                    f"{ticket_id} is {status}; only a blocked ticket or one whose run "
                    "was interrupted can be discarded"
                )
            manager = loop._manager(settings)
            if runs:
                kept.keep(run_log, manager, ticket_id, runs[0].id, "discarded")
            manager.teardown(ticket_id)
            drop(run_log, ticket_id)
            loop._ticket_status(project, ticket_id, "ready")
        if runs:
            record_phase(run_log, runs[0].id, "discarded", f"{ticket_id} · discarded")

"""The state machine of one run, as plain functions over a ``RunContext``.

``drive`` runs attempts until the run ends: implement, commit, gates, review, then
integrate an approved attempt. Retry counters come from the run's attempt rows, so a
resumed run (after a pause or a crash) counts the same way; an ``interrupted`` attempt
never counts. See ``docs/run-loop.md``.
"""

import dataclasses
import json
import tempfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from spoolhq.services.agents import (
    BackendUnavailableError,
    Budget,
    Outcome,
    RunResult,
    UnsafeSandboxError,
)
from spoolhq.services.gates import GateRun, SandboxError
from spoolhq.services.git import (
    WorktreeLinkError,
    conclude_merge,
    conflict_files,
    merge_head,
    run_git,
    unresolved_files,
)
from spoolhq.services.notes import RunNote, RunNoteError, parse_run_note
from spoolhq.services.review import ReviewResult, review
from spoolhq.services.runloop import gitlink
from spoolhq.services.runloop.cargo_lock import put_back
from spoolhq.services.runloop.commands import agent_commands
from spoolhq.services.runloop.failures import (
    Failure,
    FailureClass,
    after_rejection,
    classify_agent,
    classify_gates,
    overloaded,
    reject,
    review_failure,
    send_back,
)
from spoolhq.services.runloop.guards import (
    attempt_message,
    merge_base,
    planted_settings,
    protected_edit,
    refused_settings,
)
from spoolhq.services.runloop.integrator import IntegrationStatus
from spoolhq.services.runloop.lock_commits import head, take_out_plan
from spoolhq.services.runloop.locking import (
    lock_approved,
    lock_dependencies,
    refuse_lockfiles,
    settle_declined,
)
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.preinstall import install_worktree
from spoolhq.services.runloop.prompting import implementer_prompt
from spoolhq.services.runloop.quality import run_gates
from spoolhq.services.runloop.repair import run_format
from spoolhq.services.runloop.retries import (
    Step,
    attempts_used_up,
    over_budget,
    retries_used,
    retry_or_block,
)
from spoolhq.services.runloop.reviewing import review_inputs
from spoolhq.services.runloop.sandbox import running_attempt, sandbox_lost
from spoolhq.services.runloop.transcript import Recorder
from spoolhq.services.runloop.unverified import waived
from spoolhq.services.runs import (
    ArtifactName,
    Attempt,
    AttemptKind,
    AttemptStatus,
    append_transcript,
    record_commands,
    record_failure,
    record_prompt,
    record_repair,
    record_run_note,
    write_artifact,
)

IMPLEMENTER_MAX_TURNS = 100
__all__ = ["drive", "next_kind", "retries_used"]
PROMPTS_DIR = "prompts"
UNSAFE = "SpoolHQ can't start its agents safely"
EARLY_STOPS = (Outcome.TIMED_OUT, Outcome.MAX_TURNS, Outcome.BUDGET_EXHAUSTED)
# Where the next attempt continues after the last finished one (see next_kind).
_NEXT_KIND = {
    AttemptStatus.GATES_FAILED: AttemptKind.GATE_RETRY,
    AttemptStatus.CHANGES_REQUESTED: AttemptKind.REVIEW_RETRY,
    AttemptStatus.ERROR: AttemptKind.GATE_RETRY,  # an implementer that stopped early
}


def _git(ctx: RunContext, *args: str) -> str:
    return run_git(args, ctx.worktree.path).check().stdout


# --- deciding -------------------------------------------------------------------------


def next_kind(attempts: list[Attempt]) -> AttemptKind | None:
    """The kind of attempt a resumed run starts with; None when the last was approved
    or went to a person (only the integration is left)."""
    if not attempts:
        return AttemptKind.INITIAL
    last = attempts[-1]
    if last.status in (AttemptStatus.INTERRUPTED, AttemptStatus.RUNNING):
        return last.kind
    if last.status in (AttemptStatus.APPROVED, AttemptStatus.NEEDS_HUMAN):
        return None
    return _NEXT_KIND.get(last.status, AttemptKind.INITIAL)


def interrupted(ctx: RunContext, attempt: Attempt | None) -> Ending | None:
    """Stop between steps if another thread asked for it.

    A daemon shutdown sets ``stop`` and ``cancel`` (to stop the agent at once), so
    ``stop`` is checked first: the run is left for startup recovery, not torn down.
    """
    flags = ctx.flags
    if flags.stop.is_set():
        status, ending = AttemptStatus.INTERRUPTED, Ending(EndKind.STOPPED)
    elif flags.cancel.is_set():
        status, ending = AttemptStatus.CANCELLED, Ending(EndKind.CANCELLED)
    elif flags.pause.is_set():
        status, ending = AttemptStatus.INTERRUPTED, Ending(EndKind.PAUSED, "paused by the user")
    else:
        return None
    if attempt is not None:
        ctx.run_log.finish_attempt(attempt.id, status)
    return ending


def agent_stopped(
    ctx: RunContext,
    attempt: Attempt,
    role: str,
    outcome: Outcome,
    error: str | None,
    reset_at: datetime | None,
) -> Step:
    """Turn an agent run that didn't complete into the run's next step."""
    log = ctx.run_log
    if outcome is Outcome.CANCELLED:
        return interrupted(ctx, attempt) or Ending(EndKind.CANCELLED)
    failure = classify_agent(log, attempt, outcome)
    if outcome is Outcome.USAGE_LIMITED or outcome not in EARLY_STOPS:
        record_failure(log, attempt, failure.record())
    if outcome is Outcome.OVERLOADED:
        return overloaded(ctx, attempt, role)
    cap_h = ctx.project.limits.max_usage_pause_h
    if outcome is Outcome.USAGE_LIMITED and (
        reset_at is not None and reset_at - ctx.clock() > timedelta(hours=cap_h)
    ):
        # Weeks of waiting is a hang, not a pause; a person has to look.
        log.finish_attempt(attempt.id, AttemptStatus.ERROR)
        when = reset_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        return Ending(
            EndKind.BLOCKED,
            f"the {role} hit a usage limit that resets at {when}, more than "
            f"limits.max_usage_pause_h ({cap_h} h) away",
        )
    if outcome is Outcome.USAGE_LIMITED:
        # Paused, not failed: the cut-off attempt never counts against the retries.
        log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
        return Ending(EndKind.PAUSED, f"the {role} hit a usage limit", reset_at)
    if outcome not in EARLY_STOPS:  # error, a policy violation included: never retried
        log.finish_attempt(attempt.id, AttemptStatus.ERROR)
        return Ending(EndKind.BLOCKED, f"{role} error: {error or outcome}")
    if role == "implementer":
        write_artifact(attempt, ArtifactName.GATES, json.dumps({"stopped": outcome.value}))
        return reject(ctx, attempt, AttemptStatus.ERROR, failure) or retry_or_block(
            ctx, AttemptKind.GATE_RETRY, f"implementer stopped ({outcome})"
        )
    write_artifact(attempt, ArtifactName.REVIEW, json.dumps({"stopped": outcome.value}))
    return reject(ctx, attempt, AttemptStatus.CHANGES_REQUESTED, failure) or retry_or_block(
        ctx, AttemptKind.REVIEW_RETRY, f"reviewer stopped ({outcome})"
    )


def agent_lost(
    ctx: RunContext, attempt: Attempt, role: str, exc: BackendUnavailableError
) -> Ending:
    """A backend that went away since the check before the run (T79) pauses it: the
    ``interrupted`` attempt never counts, and there is no resume time, since a person has
    to fix it. So does an egress check that failed: that is SpoolHQ's own fault or the
    sandbox's, never the ticket's (T129)."""
    if ending := interrupted(ctx, attempt):
        return ending
    ctx.run_log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
    if isinstance(exc, UnsafeSandboxError):
        why = str(exc).rstrip().removesuffix(".")
        return Ending(
            EndKind.PAUSED, f"{UNSAFE}: {why}. Fix or update SpoolHQ, then resume the run"
        )
    return Ending(EndKind.PAUSED, f"the {role} can't run: {exc}. Fix it, then resume")


# --- the steps ------------------------------------------------------------------------


def implement(ctx: RunContext, attempt: Attempt) -> tuple[RunResult, str]:
    """Run the implementer with the writing policy; its result and full final text.
    WorktreeLinkError when no git command may run in the worktree after it."""
    policy, link = gitlink.writing_policy(ctx, attempt)
    prompt = implementer_prompt(ctx, attempt, network=policy.has_network)
    record_prompt(ctx.run_log, attempt, prompt)
    budget = ctx.project.agents.budget_per_ticket
    usage = ctx.run_log.run_usage(ctx.run.id)
    left = usd_left = None
    if budget is not None and budget.tokens is not None:
        left = max(budget.tokens - usage.weighted_tokens, 1)
    if budget is not None and budget.usd is not None:
        # API-billed backends stop mid-run at what is left (over_budget checks between steps).
        spent = Decimal(usage.cost_micro_usd or 0) / 1_000_000
        usd_left = max(Decimal(str(budget.usd)) - spent, Decimal("0.01")).quantize(
            Decimal("0.0001")
        )
    final: list[str] = []

    def on_raw(message: dict[str, Any]) -> None:
        # The full final text; RunResult.summary keeps only its last 4,000 characters.
        if message.get("type") == "result" and isinstance(message.get("result"), str):
            final.append(message["result"])
        append_transcript(attempt, message)

    # The tool caches' per-run folder, outside the repository (AgentPolicy.scratch_dir).
    with tempfile.TemporaryDirectory(prefix="spoolhq-cache-", ignore_cleanup_errors=True) as tmp:
        result = ctx.agents.implementer.run(
            prompt,
            policy.with_tools(Path(tmp), ctx.sandbox.tool_homes),
            Budget(max_turns=IMPLEMENTER_MAX_TURNS, max_usd=usd_left, max_tokens=left),
            on_event=Recorder(ctx.run_log, attempt),
            on_raw=on_raw,
            cancel=ctx.flags.cancel,
        )
    ctx.run_log.record_usage(
        attempt.id,
        result.input_tokens,
        result.output_tokens,
        result.cost_micro_usd,
        result.cache_read_tokens,
    )
    checks = [c for c in (ctx.project.commands.lint, ctx.project.commands.test) if c]
    record_commands(ctx.run_log, attempt, agent_commands(ctx.run_log, attempt, checks))
    gitlink.check_after_agent(ctx, link)
    return result, final[-1] if final else result.summary


def commit(ctx: RunContext, attempt: Attempt, label: str) -> None:
    """Commit everything in the worktree; the files changed come from git."""
    before = _git(ctx, "rev-parse", "HEAD").strip()
    message = attempt_message(ctx.ticket_id, attempt.number)
    sha = ctx.worktrees.commit_all(ctx.worktree, message)
    if sha is None and merge_head(ctx.worktree.path):  # a resolved merge with no change
        sha = conclude_merge(ctx.worktree.path, message)
    take_out_plan(ctx, attempt)
    files = _git(ctx, "diff", "--name-only", before, sha).splitlines() if sha else []
    text = f"{sha[:7]} ({len(files)} files)" if sha else "no changes"
    ctx.phase("commit", f"{label} · commit · {text}", attempt)
    write_artifact(attempt, ArtifactName.DIFF, _git(ctx, "diff", f"{ctx.worktree.base_sha}...HEAD"))


def _transcript(attempt: Attempt, message: dict[str, Any]) -> None:
    append_transcript(attempt, message)


def _worktree_state(ctx: RunContext) -> tuple[str, str]:
    return _git(ctx, "rev-parse", "HEAD"), _git(ctx, "status", "--porcelain", "-z")


def run_review(ctx: RunContext, attempt: Attempt, gate_run: GateRun) -> ReviewResult | None:
    """Review the committed diff; None if the reviewer changed the worktree."""
    inputs = review_inputs(ctx, gate_run)
    before = _worktree_state(ctx)
    result = review(
        inputs,
        ctx.agents.reviewer,
        home=ctx.home,
        override_dir=ctx.workspace / PROMPTS_DIR,
        on_raw=lambda message: _transcript(attempt, message),
        cancel=ctx.flags.cancel,
    )
    ctx.run_log.record_usage(
        attempt.id,
        result.input_tokens,
        result.output_tokens,
        result.cost_micro_usd,
        result.cache_read_tokens,
    )
    write_artifact(
        attempt, ArtifactName.REVIEW, json.dumps(dataclasses.asdict(result), default=str)
    )
    gitlink.sweep(ctx)
    return result if _worktree_state(ctx) == before else None


def integrate(ctx: RunContext) -> Step:
    """Hand the approved work to the integrator. A conflict goes back to the implementer
    once, and gates failing on the merged code use the gate retries."""
    result = ctx.integrator.integrate(ctx)
    tid = ctx.ticket_id
    if result.status is not IntegrationStatus.HELD:
        ctx.step("integrate", "passed" if result.status is IntegrationStatus.MERGED else "failed")
    if result.status is IntegrationStatus.MERGED:
        detail = f" {result.message}" if result.message else ""
        ctx.phase("integrate", f"{tid} · integrate · merged{detail}")
        return Ending(EndKind.DONE)
    if result.status is IntegrationStatus.HELD:
        ctx.phase("integrate", result.message)
        return Ending(EndKind.HELD, result.message)
    ctx.phase("integrate", f"{tid} · integrate · {result.status}")
    if result.status is IntegrationStatus.GATES_FAILED:
        return retry_or_block(ctx, AttemptKind.GATE_RETRY, "gates failed", result.message)
    if result.status is IntegrationStatus.CONFLICT and not any(
        attempt.kind is AttemptKind.CONFLICT_RETRY
        and attempt.status is not AttemptStatus.INTERRUPTED
        for attempt in ctx.run_log.list_attempts(ctx.run.id)
    ):
        return AttemptKind.CONFLICT_RETRY
    return Ending(EndKind.BLOCKED, result.message)


def repair_format(ctx: RunContext, attempt: Attempt, label: str, gate_run: GateRun) -> GateRun:
    """Format failed and nothing before it: run the project's formatter once, commit
    what it changed and run the gates again. Not an attempt; recorded on this one and
    in its transcript. Without a ``format`` command the gates' result stands. Without
    ``format_check`` the format gate ran ``format`` itself, and that run is the repair."""
    gate_ran = not ctx.project.commands.format_check
    repair = run_format(ctx, attempt, gate_ran)
    if repair is None:
        return gate_run
    if repair.get("files"):
        commit(ctx, attempt, f"{label} · format")
        gate_run = run_gates(ctx, attempt, label)
    record_repair(ctx.run_log, attempt, {**repair, "gates_passed": gate_run.passed})
    after = "✓ passed" if gate_run.passed else "✗ still failing"
    text = f"{label} · repair · {repair['command']} · {len(repair.get('files', []))} files"
    ctx.phase("repair", f"{text} · {after}", attempt)
    return gate_run


def check_resolved(ctx: RunContext, attempt: Attempt, conflicted: tuple[str, ...]) -> Ending | None:
    """After a conflict retry: nothing unmerged and no marker left, else blocked, the
    attempt failed as ``merge_conflict`` on the files left."""
    left = unresolved_files(ctx.worktree.path, conflicted)
    if not left:
        return None
    failure = Failure(FailureClass.MERGE_CONFLICT, tuple(left))
    stopped = reject(ctx, attempt, AttemptStatus.CONFLICT, failure)
    return stopped or Ending(EndKind.BLOCKED, f"merge conflict with main in: {', '.join(left)}")


def implement_step(ctx: RunContext, attempt: Attempt, label: str) -> Step | None:
    """Implement and commit, then the checks on what the agent wrote: settings, protected
    files, lockfiles, its run note, and its dependencies locked (T97). None to go on."""
    start = head(ctx)
    ctx.phase("implement", f"{label} · implement ({attempt.kind})", attempt)
    ctx.step("implement", "running", attempt)
    resolving = attempt.kind is AttemptKind.CONFLICT_RETRY
    conflicted = conflict_files(ctx.worktree.path) if resolving else ()
    if ending := refused_settings(ctx, attempt):
        return ending
    try:
        result, final_text = implement(ctx, attempt)
    except BackendUnavailableError as exc:
        return agent_lost(ctx, attempt, "implementer", exc)
    if resolving and result.outcome in (Outcome.COMPLETED, *EARLY_STOPS):
        # Committing would conclude the merge, so the markers are checked first.
        if ending := check_resolved(ctx, attempt, conflicted):
            ctx.step("implement", "failed", attempt)
            return ending
    if result.outcome in EARLY_STOPS:
        commit(ctx, attempt, label)  # keep what it did; the retry continues from it
        settled = put_back(ctx, attempt, start)
        if stopped := planted_settings(ctx, attempt) or refuse_lockfiles(
            ctx, attempt, start, settled
        ):
            return stopped
    if result.outcome is not Outcome.COMPLETED:
        if result.outcome not in (Outcome.CANCELLED, Outcome.USAGE_LIMITED, Outcome.OVERLOADED):
            ctx.step("implement", "failed", attempt)
        return agent_stopped(
            ctx, attempt, "implementer", result.outcome, result.error, result.reset_at
        )
    try:
        note: RunNote | str = parse_run_note(final_text, ctx.project.notes.decision_areas)
    except RunNoteError as exc:
        note = str(exc)
    commit(ctx, attempt, label)
    settled = put_back(ctx, attempt, start)
    ctx.step("implement", "failed" if isinstance(note, str) else "passed", attempt)
    if ending := planted_settings(ctx, attempt):
        return ending
    if problem := protected_edit(ctx):
        ctx.step("policy", "failed", attempt)
        return send_back(ctx, attempt, problem, Failure(FailureClass.POLICY_DENIED, ("edit",)))
    if step := refuse_lockfiles(ctx, attempt, start, settled):
        return step
    if isinstance(note, str):
        return send_back(ctx, attempt, note, Failure(FailureClass.AGENT_ERROR, ("run_note",)))
    decisions = [dataclasses.asdict(decision) for decision in note.decisions]
    ctx.run = record_run_note(ctx.run_log, ctx.run.id, note.progress, note.summary, decisions)
    # Against main, not this attempt's start: a dependency an earlier attempt added unlocked.
    removed = [path for path in settled if not (ctx.worktree.path / path).exists()]
    return lock_dependencies(ctx, attempt, merge_base(ctx), removed=removed)


def attempt_once(ctx: RunContext, attempt: Attempt) -> Step:
    """One attempt: implement, commit, lock, gates, review. The next step of the run. A
    ``lock`` attempt (approved dependencies) locks instead of implementing."""
    label, locking = f"{ctx.ticket_id} attempt {attempt.number}", attempt.kind is AttemptKind.LOCK
    settle_declined(ctx, attempt)
    if locking and (step := lock_approved(ctx, attempt)):
        return step
    if step := install_worktree(ctx, attempt, label):
        return step
    if not locking and (step := implement_step(ctx, attempt, label)):
        return step
    if ending := interrupted(ctx, attempt):
        return ending

    ctx.step("gates", "running", attempt)
    gate_run = run_gates(ctx, attempt, label)
    if not gate_run.passed and classify_gates(gate_run).cls is FailureClass.FORMAT:
        gate_run = repair_format(ctx, attempt, label, gate_run)
    ctx.step("gates", "passed" if gate_run.passed else "failed", attempt)
    if not gate_run.passed:
        failed = reject(ctx, attempt, AttemptStatus.GATES_FAILED, classify_gates(gate_run))
        detail = gate_run.failed_commands
        return failed or retry_or_block(ctx, AttemptKind.GATE_RETRY, "gates failed", detail)
    if ending := interrupted(ctx, attempt):
        return ending

    ctx.step("review", "running", attempt)
    try:
        reviewed = run_review(ctx, attempt, gate_run)
    except BackendUnavailableError as exc:
        ctx.step("review", "failed", attempt)
        return agent_lost(ctx, attempt, "reviewer", exc)
    waive = reviewed is not None and waived(ctx.project, reviewed, gates_passed=gate_run.passed)
    passed = waive or (reviewed is not None and reviewed.verdict in ("approved", "needs_human"))
    ctx.step("review", "passed" if passed else "failed", attempt)
    if reviewed is None:
        ctx.run_log.finish_attempt(attempt.id, AttemptStatus.ERROR)
        return Ending(EndKind.BLOCKED, "reviewer changed the worktree")
    if reviewed.verdict is None:
        return agent_stopped(
            ctx, attempt, "reviewer", reviewed.run_outcome, reviewed.summary, reviewed.reset_at
        )
    detail = f" ({reviewed.rule})" if reviewed.verdict == "changes_requested" else ""
    ctx.phase("review", f"{label} · review · {reviewed.verdict}{detail}", attempt)
    if passed:
        # needs_human: no readable review. The merge policy sends it to a person.
        approved = reviewed.verdict != "needs_human"
        status = AttemptStatus.APPROVED if approved else AttemptStatus.NEEDS_HUMAN
        ctx.run_log.finish_attempt(attempt.id, status)
        return integrate(ctx)
    failure = review_failure(ctx, attempt, reviewed)
    failed = reject(ctx, attempt, AttemptStatus.CHANGES_REQUESTED, failure)
    return after_rejection(ctx, reviewed, failed)


def drive(ctx: RunContext, kind: AttemptKind | None) -> Ending:
    """Run attempts from ``kind`` until the run ends; ``None`` starts at the integration."""
    try:
        return gitlink.broken_link(ctx) or _drive(ctx, kind)
    except SandboxError as exc:
        attempt = running_attempt(ctx)
        return interrupted(ctx, attempt) or sandbox_lost(ctx, attempt, exc)
    except WorktreeLinkError as exc:  # raised before any git command there
        attempt = running_attempt(ctx)
        return interrupted(ctx, attempt) or gitlink.link_lost(ctx, attempt, exc)


def _drive(ctx: RunContext, kind: AttemptKind | None) -> Ending:
    step: Step = integrate(ctx) if kind is None else kind
    while not isinstance(step, Ending):
        if ending := interrupted(ctx, None):
            return ending
        if ctx.ceiling is not None and (reason := ctx.ceiling()):
            return Ending(EndKind.PAUSED, reason)  # the run's budget, not this ticket's
        if reason := over_budget(ctx) or attempts_used_up(ctx, step):
            return Ending(EndKind.BLOCKED, reason)
        attempt = ctx.run_log.start_attempt(ctx.run.id, step, backend=ctx.agents.implementer.name)
        step = attempt_once(ctx, attempt)
    return step

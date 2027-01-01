"""What a failed attempt failed on (T71): a class from a closed list, every identifier
that failed, and the fingerprint and the hash of the gates' output that the loop compares to
stop when nothing improves.

A gate run is classified by its first failing gate in run order; the format gate runs
before lint, so formatting is ``format`` by that gate's exit code. No gate's output is
read to decide a class. See ``docs/run-loop.md#failure-classes``.
"""

import json
from dataclasses import dataclass, replace
from datetime import timedelta
from enum import StrEnum
from typing import Any

from spoolhq.services.agents import Outcome
from spoolhq.services.gates import GATE_OK, GateResult, GateRun, failure_detail
from spoolhq.services.review import ReviewResult, plan_problem
from spoolhq.services.runloop.failing import first_tests
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.retries import ROUND_STARTS, Step, retry_or_block, this_round
from spoolhq.services.runs import (
    ArtifactName,
    Attempt,
    AttemptKind,
    AttemptStatus,
    EventKind,
    RunLog,
    record_failure,
    write_artifact,
)


class FailureClass(StrEnum):
    INSTALL = "install"
    FORMAT = "format"
    LINT = "lint"
    TEST = "test"
    COVERAGE = "coverage"
    FILE_SIZE = "file_size"
    SECRET_SCAN = "secret_scan"  # noqa: S105 - a gate name
    TEST_GUARD = "test_guard"
    SMOKE = "smoke"
    UI_SHELL = "ui_shell"
    ACCEPTANCE = "acceptance"
    BUG_PROOF = "bug_proof"
    """A bug's tests pass on the code without the fix (T146)."""
    REVIEW = "review"
    AGENT_ERROR = "agent_error"
    USAGE_LIMITED = "usage_limited"
    PROVIDER_OVERLOADED = "provider_overloaded"
    POLICY_DENIED = "policy_denied"
    MERGE_CONFLICT = "merge_conflict"
    LOCKFILE_EDITED = "lockfile_edited"
    """The agent edited a lockfile, which only the ``lock`` command writes (T97)."""
    UNKNOWN = "unknown"


# Waits before each automatic resume after a provider overload (T91), the last repeated.
OVERLOAD_BACKOFF = (timedelta(minutes=5), timedelta(minutes=15), timedelta(minutes=45))
NO_PROGRESS = "no_progress"
"""``failure.stop`` of the attempt that ended its ticket for failing like the one before."""
_GATE_CLASSES = {
    c.value: c
    for c in FailureClass
    if c
    not in (
        FailureClass.REVIEW,
        FailureClass.AGENT_ERROR,
        FailureClass.USAGE_LIMITED,
        FailureClass.PROVIDER_OVERLOADED,
        FailureClass.POLICY_DENIED,
        FailureClass.MERGE_CONFLICT,
        FailureClass.LOCKFILE_EDITED,
    )
}
"""The classes a failing gate's name can be."""


@dataclass(frozen=True)
class Failure:
    cls: FailureClass
    failed: tuple[str, ...] = ()
    """What failed, in run order: gate names (``format`` and ``coverage`` included),
    ``item N`` for "Done when" items not met or not checked, ``scope <file>``
    for changes outside the scope, ``product <kind> <file> <other file>`` for product
    problems sent back, the agent's outcome, denied commands."""
    comparable: bool = True
    """False with a product problem to fix: its files don't tell two problems apart, so the
    same fingerprint again doesn't mean nothing improved."""
    detail: str | None = None
    """A hash of what exactly the gates failed on (T127); None for a failure without gate output,
    which the fingerprint alone describes."""
    progress: bool = False
    """A review that found solved all that the one before it asked for (T129)."""

    @property
    def fingerprint(self) -> str:
        return f"{self.cls}:{','.join(sorted(self.failed))}"

    def describe(self) -> str:
        return f"{self.cls} ({', '.join(self.failed)})" if self.failed else str(self.cls)

    def record(self, stop: str | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {
            "class": self.cls.value,
            "failed": list(self.failed),
            "fingerprint": self.fingerprint,
        }
        if self.detail is not None:
            data["detail"] = self.detail
        if self.progress:
            data["progress"] = True
        return {**data, "stop": stop} if stop else data

    def same_as(self, before: dict[str, Any] | None) -> bool:
        """``before`` is the record of the same failure. One of a gate from before T127 has no
        detail, so it never is."""
        return (
            before is not None
            and before.get("fingerprint") == self.fingerprint
            and before.get("detail") == self.detail
        )


def _guard_ids(result: GateResult) -> list[str]:
    lines = [line for line in result.excerpt.splitlines() if line.strip()]
    coverage_only = bool(lines) and all(line.startswith("Coverage") for line in lines)
    return ["coverage" if coverage_only else "test_guard"]


def classify_gates(gate_run: GateRun) -> Failure:
    """The class of the first failing gate, and every failing one in run order. A gate
    with no class of its own is ``unknown``."""
    failed: list[str] = []
    failing = [result for result in gate_run.results if result.status not in GATE_OK]
    for result in failing:
        if result.name == "test_guard":
            failed += _guard_ids(result)
        else:
            failed.append(result.name)
    first = _GATE_CLASSES.get(failed[0], FailureClass.UNKNOWN) if failed else FailureClass.UNKNOWN
    return Failure(first, tuple(dict.fromkeys(failed)), detail=failure_detail(failing))


def classify_review(result: ReviewResult) -> Failure:
    items = [f"item {item.index}" for item in result.unmet()]
    files = [f"scope {finding.file}" for finding in result.scope_findings]
    clashes = [f"product {p.kind} {p.file} {p.against.file}" for p in result.to_fix()]
    failed = tuple(dict.fromkeys([*items, *files, *clashes]))
    return Failure(FailureClass.REVIEW, failed, comparable=not clashes)


def review_failure(ctx: RunContext, attempt: Attempt, result: ReviewResult) -> Failure:
    """``classify_review``, and whether the round was progress: an earlier review of the same
    round sent the work back, and none of what is open now was open there. A product problem
    counts as open before when the reviewer says which earlier one it repeats. The first
    rejection of a round has none before it, so its retry counts as it always did."""
    failure = classify_review(result)
    rejected = [
        a
        for a in this_round(ctx.run_log.list_attempts(ctx.run.id))
        if a.id < attempt.id
        and a.status is AttemptStatus.CHANGES_REQUESTED
        and (a.failure or {}).get("class") == FailureClass.REVIEW.value
    ]
    if not rejected or any(problem.repeats for problem in result.to_fix()):
        return failure
    before = {name for name in (rejected[-1].failure or {})["failed"] if _is_exact(name)}
    return replace(failure, progress=not before.intersection(failure.failed))


def _is_exact(name: str) -> bool:
    """An item or a scope finding; the files of a product problem don't tell two apart."""
    return not name.startswith("product ")


def denied_commands(run_log: RunLog, attempt: Attempt) -> tuple[str, ...]:
    """What the attempt's agent was denied by policy, each once, in order."""
    found: dict[str, None] = {}
    for event in run_log.events_since(0, run_id=attempt.run_id, limit=100_000):
        if event.attempt_id == attempt.id and event.kind is EventKind.AGENT_DENIED:
            found[target(str(event.payload.get("input_summary", "")))] = None
    return tuple(found)


def target(summary: str) -> str:
    """A tool call's command or path from its input JSON, else the raw text (as the Run
    tab's transcript shows it)."""
    try:
        data = json.loads(summary)
    except ValueError:
        data = None
    if isinstance(data, str):  # Codex's command is a plain string
        return data[:200]
    if isinstance(data, dict):
        for key in ("command", "file_path", "path", "pattern"):
            if isinstance(data.get(key), str):
                return str(data[key])
    return summary[:200]


def classify_agent(run_log: RunLog, attempt: Attempt, outcome: Outcome) -> Failure:
    """An agent run that didn't complete: a usage limit, a policy denial that ended it,
    or an agent error (crash, timeout, turn or budget limit, nothing returned)."""
    if outcome is Outcome.USAGE_LIMITED:
        return Failure(FailureClass.USAGE_LIMITED, (outcome.value,))
    if outcome is Outcome.OVERLOADED:
        return Failure(FailureClass.PROVIDER_OVERLOADED, (outcome.value,))
    denied = denied_commands(run_log, attempt) if outcome is Outcome.ERROR else ()
    if denied:
        return Failure(FailureClass.POLICY_DENIED, denied)
    return Failure(FailureClass.AGENT_ERROR, (outcome.value,))


def overload_paused(attempt: Attempt) -> bool:
    """An attempt a provider overload cut off (T91): a pause, never counted as an attempt."""
    return (attempt.failure or {}).get("class") == FailureClass.PROVIDER_OVERLOADED.value


def overloaded(ctx: RunContext, attempt: Attempt, role: str) -> Ending:
    """Pause after a provider overload: the attempt is ``interrupted``, so it never counts
    against the retries or the no-progress check. Resume by itself after a backing-off
    wait, up to ``limits.max_overload_resumes`` in a row; then wait for a person."""
    log = ctx.run_log
    log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
    in_a_row = 0
    for earlier in reversed(log.list_attempts(ctx.run.id)):
        if not overload_paused(earlier):
            break
        in_a_row += 1
    resumes = in_a_row - 1  # this attempt is one of them
    most = ctx.project.limits.max_overload_resumes
    reason = f"the {role}'s provider is overloaded"
    if resumes >= most:
        return Ending(
            EndKind.PAUSED,
            f"{reason} after {resumes} automatic resumes (limits.max_overload_resumes); "
            "resume the run to try again, or cancel it",
        )
    wait = OVERLOAD_BACKOFF[min(resumes, len(OVERLOAD_BACKOFF) - 1)]
    return Ending(
        EndKind.PAUSED, f"{reason}; automatic resume {resumes + 1} of {most}", ctx.clock() + wait
    )


def reject(
    ctx: RunContext, attempt: Attempt, status: AttemptStatus, failure: Failure
) -> Ending | None:
    """Finish the failed attempt with its failure recorded. When a retry failed exactly
    like the attempt before it, stop the ticket: blocked, ``failure.stop`` set, and the
    retries left unspent. A person's attempt (``ROUND_STARTS``) starts a fresh history, and
    a failure that isn't ``comparable`` never stops it. An attempt without an agent is never
    compared, on either side (T126)."""
    log = ctx.run_log
    record_failure(log, attempt, failure.record())
    done = log.finish_attempt(attempt.id, status)
    ctx.phase("failed", f"{ctx.ticket_id} attempt {attempt.number} · {failure.describe()}", attempt)
    if attempt.kind in ROUND_STARTS or not failure.comparable or not done.agent_started:
        return None
    earlier = [
        a
        for a in log.list_attempts(ctx.run.id)
        if a.id < attempt.id and a.agent_started and a.status is not AttemptStatus.INTERRUPTED
    ]
    before = earlier[-1] if earlier else None
    if before is None or not failure.same_as(before.failure):
        return None
    record_failure(log, attempt, failure.record(stop=NO_PROGRESS))
    reason = (
        f"no progress: attempts {before.number} and {attempt.number} failed the same way, "
        f"{failure.describe()}"
    )
    if failure.detail is not None and (tests := first_tests(ctx.workspace, attempt)):
        reason += f": {tests}"
    if failure.cls is FailureClass.COVERAGE:
        reason += (
            f". If lower coverage is right here, run `spool coverage reset {ctx.project.name}` "
            "to lower the mark (it doesn't change the floor), then unblock the ticket."
        )
    return Ending(EndKind.BLOCKED, reason)


def after_rejection(ctx: RunContext, reviewed: ReviewResult, stopped: Ending | None) -> Step:
    """The step after ``changes_requested``. When items that could not be checked are all
    that is wrong, another attempt can't fix them and a person decides: blocked at once.
    Otherwise retry as usual, and a block also names those items."""
    problem = plan_problem(reviewed.items)
    fixable = (
        reviewed.scope_findings
        or reviewed.to_fix()
        or any(i.result == "not_met" for i in reviewed.items)
    )
    if problem and not fixable:
        return Ending(EndKind.BLOCKED, problem)
    step = stopped or retry_or_block(ctx, AttemptKind.REVIEW_RETRY, "changes requested")
    if problem and isinstance(step, Ending):
        return replace(step, reason=f"{step.reason}; {problem}")
    return step


def send_back(ctx: RunContext, attempt: Attempt, message: str, failure: Failure) -> Step:
    """Fail the attempt with ``message`` and hand it back to the agent as a gate retry."""
    ctx.phase("implement", f"{ctx.ticket_id} attempt {attempt.number} · {message}", attempt)
    write_artifact(attempt, ArtifactName.GATES, json.dumps({"stopped": message, "refused": True}))
    ending = reject(ctx, attempt, AttemptStatus.ERROR, failure)
    return ending or retry_or_block(ctx, AttemptKind.GATE_RETRY, message)

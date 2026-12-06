"""What a failed attempt failed on (T71): a class from a closed list, every identifier
that failed, and the fingerprint the loop compares to stop when nothing improves.

A gate run is classified by its first failing gate in run order. Formatting has no gate
of its own (the project's lint command runs its formatter's check), so a failing lint
gate's output is read for a formatter's message and a lint tool's: whichever comes first
in the output comes first in the list. See ``docs/run-loop.md#failure-classes``.
"""

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from spoolhq.services.agents import Outcome
from spoolhq.services.gates import GATE_OK, GateResult, GateRun
from spoolhq.services.review import ReviewResult
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.retries import ROUND_STARTS
from spoolhq.services.runs import (
    Attempt,
    AttemptStatus,
    EventKind,
    RunLog,
    record_failure,
)


class FailureClass(StrEnum):
    FORMAT = "format"
    LINT = "lint"
    TEST = "test"
    COVERAGE = "coverage"
    FILE_SIZE = "file_size"
    SECRET_SCAN = "secret_scan"  # noqa: S105 - a gate name
    TEST_GUARD = "test_guard"
    ACCEPTANCE = "acceptance"
    REVIEW = "review"
    AGENT_ERROR = "agent_error"
    USAGE_LIMITED = "usage_limited"
    POLICY_DENIED = "policy_denied"
    UNKNOWN = "unknown"


NO_PROGRESS = "no_progress"
"""``failure.stop`` of the attempt that ended its ticket for failing like the one before."""
# A formatter's check: Prettier, ruff format and black, Biome, rustfmt, eslint-plugin-prettier.
_FORMAT_SIGNS = re.compile(
    r"code style issues|run prettier|would reformat|formatter would have printed"
    r"|^diff in |prettier/prettier",
    re.IGNORECASE | re.MULTILINE,
)
# A lint or type checker's errors: ruff and mypy, ESLint, tsc, clippy.
_LINT_SIGNS = re.compile(
    r"found \d+ errors?|\d+ problems? \(|error TS\d+|:\d+(:\d+)?: error|^error(\[\w+\])?:",
    re.IGNORECASE | re.MULTILINE,
)
_LOG_CHARS = 1_000_000
_GATE_CLASSES = {
    c.value: c
    for c in FailureClass
    if c not in (FailureClass.REVIEW, FailureClass.AGENT_ERROR, FailureClass.USAGE_LIMITED)
}
"""The classes a failing gate's name can be; install and smoke have none."""


@dataclass(frozen=True)
class Failure:
    cls: FailureClass
    failed: tuple[str, ...] = ()
    """What failed, in run order: gate names (``format`` and ``coverage`` included),
    ``item N`` for unmet "Done when" items, the agent's outcome, denied commands."""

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
        return {**data, "stop": stop} if stop else data


def _output(result: GateResult) -> str:
    """The gate's full log when it has one, else its excerpt."""
    try:
        if result.log_path is not None:
            with result.log_path.open(encoding="utf-8", errors="replace") as log:
                return log.read(_LOG_CHARS)
    except OSError:
        pass
    return result.excerpt


def _lint_ids(output: str) -> list[str]:
    found = [
        (match.start(), name)
        for name, pattern in (("format", _FORMAT_SIGNS), ("lint", _LINT_SIGNS))
        if (match := pattern.search(output))
    ]
    return [name for _, name in sorted(found)] or ["lint"]


def _guard_ids(result: GateResult) -> list[str]:
    lines = [line for line in result.excerpt.splitlines() if line.strip()]
    coverage_only = bool(lines) and all(line.startswith("Coverage") for line in lines)
    return ["coverage" if coverage_only else "test_guard"]


def classify_gates(gate_run: GateRun) -> Failure:
    """The class of the first failing gate, and every failing one in run order. A gate
    with no class of its own (install, smoke) is ``unknown``."""
    failed: list[str] = []
    for result in gate_run.results:
        if result.status in GATE_OK:
            continue
        if result.name == "lint":
            failed += _lint_ids(_output(result))
        elif result.name == "test_guard":
            failed += _guard_ids(result)
        else:
            failed.append(result.name)
    first = _GATE_CLASSES.get(failed[0], FailureClass.UNKNOWN) if failed else FailureClass.UNKNOWN
    return Failure(first, tuple(dict.fromkeys(failed)))


def classify_review(result: ReviewResult) -> Failure:
    return Failure(FailureClass.REVIEW, tuple(f"item {item.index}" for item in result.unmet()))


def denied_commands(run_log: RunLog, attempt: Attempt) -> tuple[str, ...]:
    """What the attempt's agent was denied by policy, each once, in order."""
    found: dict[str, None] = {}
    for event in run_log.events_since(0, run_id=attempt.run_id, limit=100_000):
        if event.attempt_id == attempt.id and event.kind is EventKind.AGENT_DENIED:
            found[_target(str(event.payload.get("input_summary", "")))] = None
    return tuple(found)


def _target(summary: str) -> str:
    """A tool call's command or path from its input JSON, else the raw text (as the Run
    tab's transcript shows it)."""
    try:
        data = json.loads(summary)
    except ValueError:
        data = None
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
    denied = denied_commands(run_log, attempt) if outcome is Outcome.ERROR else ()
    if denied:
        return Failure(FailureClass.POLICY_DENIED, denied)
    return Failure(FailureClass.AGENT_ERROR, (outcome.value,))


def reject(
    ctx: RunContext, attempt: Attempt, status: AttemptStatus, failure: Failure
) -> Ending | None:
    """Finish the failed attempt with its failure recorded. When a retry failed exactly
    like the attempt before it, stop the ticket: blocked, ``failure.stop`` set, and the
    retries left unspent. A person's attempt (``ROUND_STARTS``) starts a fresh history."""
    log = ctx.run_log
    record_failure(log, attempt, failure.record())
    log.finish_attempt(attempt.id, status)
    ctx.phase("failed", f"{ctx.ticket_id} attempt {attempt.number} · {failure.describe()}", attempt)
    if attempt.kind in ROUND_STARTS:
        return None
    earlier = [
        a
        for a in log.list_attempts(ctx.run.id)
        if a.id < attempt.id and a.status is not AttemptStatus.INTERRUPTED
    ]
    before = earlier[-1] if earlier else None
    if before is None or (before.failure or {}).get("fingerprint") != failure.fingerprint:
        return None
    record_failure(log, attempt, failure.record(stop=NO_PROGRESS))
    return Ending(
        EndKind.BLOCKED,
        f"no progress: attempts {before.number} and {attempt.number} failed the same way, "
        f"{failure.describe()}",
    )

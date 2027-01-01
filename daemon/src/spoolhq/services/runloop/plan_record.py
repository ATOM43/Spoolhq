"""What a plan run leaves in the run log: its steps, its usage and how it ended."""

from typing import Any

from spoolhq.services.planner import PlanResult, UiSpecResult
from spoolhq.services.runloop.model import record_step
from spoolhq.services.runloop.ui_spec import UiSpecStep
from spoolhq.services.runs import Attempt, AttemptStatus, RunLog, RunStatus
from spoolhq.services.stack import StackResult


class PlanSteps:
    """A plan run's ``step`` events: at most one step runs, and ``end`` ends it."""

    def __init__(self, run_log: RunLog, attempt: Attempt) -> None:
        self._log, self._attempt = run_log, attempt
        self._name: str | None = None
        self._tries = 1

    def _record(self, state: str, reused: str | None = None) -> None:
        assert self._name is not None  # noqa: S101 - a programming error
        extra = {"attempt": self._tries, **({"reused": reused} if reused else {})}
        record_step(self._log, self._attempt.run_id, self._name, state, self._attempt, extra)

    def start(self, name: str, *, running: bool = True) -> None:
        """``running`` false is for a step that is about to be skipped."""
        self._name, self._tries = name, 1
        if running:
            self._record("running")

    def retry(self) -> None:
        """The step's agent is asked again after an invalid answer."""
        self._tries += 1
        self._record("running")

    def end(self, state: str, reused: str | None = None) -> None:
        if self._name is not None:
            self._record(state, reused)
            self._name = None


def add_usage(
    run_log: RunLog, attempt: Attempt, used: PlanResult | UiSpecResult | StackResult[Any]
) -> None:
    run_log.record_usage(
        attempt.id,
        used.input_tokens,
        used.output_tokens,
        used.cost_micro_usd,
        used.cache_read_tokens,
    )


def record_end(
    run_log: RunLog,
    attempt: Attempt,
    result: PlanResult | None,
    error: str | None,
    step: UiSpecStep,
    cancelled: bool,
    stopped: str | None,
    feature: str | None,
) -> None:
    """``stopped`` says why a cancelled run wasn't cancelled by the user."""
    if result is not None:
        add_usage(run_log, attempt, result)
    reason: str | None
    if error is None and result is not None:
        reason = f"{len(result.written)} draft tickets written"
        reason += f" for {feature}" if feature else ""
        if result.rejected:
            reason += f"; {len(result.rejected)} items to fix before approval"
        if step.summary:
            reason += f"; {step.summary}"
        statuses = (AttemptStatus.APPROVED, RunStatus.DONE)
    elif cancelled or step.cancelled:
        reason = f"cancelled: {stopped}" if stopped else "cancelled by the user"
        statuses = (AttemptStatus.CANCELLED, RunStatus.CANCELLED)
    else:
        reason, statuses = error, (AttemptStatus.ERROR, RunStatus.BLOCKED)
    run_log.finish_attempt(attempt.id, statuses[0])
    run_log.set_run_status(attempt.run_id, statuses[1], reason)

"""One question to the planner's read-only agent: what an empty project is built on, or which
packages existing code lacks. What it answers is checked by code and asked again once."""

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from spoolhq.core.tokens import weighted_tokens
from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    AgentRunner,
    Budget,
    Outcome,
    RunResult,
    repo_settings_refusal,
)
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.projects import Project
from spoolhq.services.stack.choice import PlannedStack, StackError

ATTEMPTS = 2
MAX_SHOWN = 80


@dataclass(frozen=True)
class StackResult[T]:
    """What the agent run did; ``answer`` is None with an ``error``."""

    answer: T | None
    error: str | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_micro_usd: int | None


@dataclass(frozen=True)
class StackStep:
    """Exactly one of ``stack`` and ``error`` is set."""

    stack: PlannedStack | None = None
    error: str | None = None
    run: StackResult[Any] | None = None
    """The agent run, when one was needed."""
    reused: str | None = None


def read_block[M: BaseModel](text: str, tag: str, model: type[M]) -> tuple[M | None, list[str]]:
    """The one ``<tag>`` block in the agent's final message, or what is wrong with it."""
    # Half a surrogate pair can't be written to a file.
    parts = text.encode("utf-8", "replace").decode("utf-8").split(f"<{tag}>")
    if len(parts) != 2 or parts[1].count(f"</{tag}>") != 1:
        return None, [f"the final message must have exactly one <{tag}>…</{tag}> block"]
    try:
        return model.model_validate_json(parts[1].partition(f"</{tag}>")[0].strip()), []
    except ValidationError as exc:
        return None, [
            f"<{tag}> {'.'.join(map(str, error['loc']))[:MAX_SHOWN]}: {error['msg']}"
            for error in exc.errors()
        ]


def ignore(_event: AgentEvent) -> None:
    pass


def ask_agent[T](
    settings: Project,
    runner: AgentRunner,
    prompt: Callable[[Sequence[str]], str],
    check: Callable[[str], tuple[T | None, list[str]]],
    *,
    what: str,
    turns: int,
    home: Path,
    cancel: threading.Event,
    on_raw: RawCallback | None,
    on_event: EventCallback,
    on_retry: Callable[[], None] | None,
) -> StackResult[T]:
    """One read-only run of the planner's agent, asked again once with what ``check`` finds
    wrong, within the budget of a ticket. ``what`` names it in an error."""
    policy = AgentPolicy.read_only_for(settings.repo_path, home, role="planner")
    if refused := repo_settings_refusal(runner, settings.repo_path):
        raise StackError(refused)
    limit = settings.agents.budget_per_ticket
    cap = limit.tokens if limit is not None else None
    results: list[RunResult] = []
    final: list[str] = []
    errors: list[str] = []

    def finish(error: str | None, answer: T | None = None) -> StackResult[T]:
        costs = [r.cost_micro_usd for r in results if r.cost_micro_usd is not None]
        return StackResult(
            answer=answer,
            error=error,
            input_tokens=sum(r.input_tokens for r in results),
            output_tokens=sum(r.output_tokens for r in results),
            cache_read_tokens=sum(r.cache_read_tokens for r in results),
            cost_micro_usd=sum(costs) if costs else None,
        )

    def capture(message: dict[str, Any]) -> None:
        # The result's full final text; RunResult.summary keeps only its end.
        if message.get("type") == "result" and isinstance(message.get("result"), str):
            final.append(message["result"])
        if on_raw is not None:
            on_raw(message)

    for attempt in range(ATTEMPTS):
        used = sum(
            weighted_tokens(r.input_tokens, r.output_tokens, r.cache_read_tokens) for r in results
        )
        if cap is not None and used >= cap:
            return finish(f"{what}: budget used up: {used:,} of {cap:,} weighted tokens")
        if attempt > 0 and on_retry is not None:
            on_retry()
        final.clear()
        left = None if cap is None else cap - used
        result = runner.run(
            prompt(errors),
            policy,
            Budget(max_turns=turns, max_usd=None, max_tokens=left),
            on_event=on_event,
            on_raw=capture,
            cancel=cancel,
        )
        results.append(result)
        if cancel.is_set():  # also just after the agent's last word: nothing is written
            return finish(f"{what} ended: cancelled")
        if result.outcome is not Outcome.COMPLETED:
            detail = f": {result.error}" if result.error else ""
            return finish(f"{what} ended: {result.outcome.value}{detail}")
        answer, errors = check(final[-1] if final else result.summary)
        if answer is not None:
            return finish(None, answer)
    return finish(f"{what} invalid: " + "; ".join(errors))

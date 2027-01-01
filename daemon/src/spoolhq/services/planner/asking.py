"""Asking the planner's agent for one block of JSON: read-only, and once more with the reason
when the answer can't be read. Drafting tickets, describing a project and the audit do it."""

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from spoolhq.core.tokens import weighted_tokens
from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    AgentRunner,
    Budget,
    Outcome,
    RunResult,
)
from spoolhq.services.agents.runner import RawCallback
from spoolhq.services.planner.model import PlannerError
from spoolhq.services.planner.planner import PLANNER_MAX_TURNS

_FENCE_RE = re.compile(r"\A```[A-Za-z]*\n(.*)\n```\Z", re.DOTALL)


class Unreadable(PlannerError):
    """The answer's shape can't be read; the message says why, for the retry."""


@dataclass(frozen=True)
class Answer[T]:
    """What the calls gave and used; ``error`` is None when ``value`` was read."""

    value: T | None
    outcome: Outcome
    error: str | None
    attempts: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_micro_usd: int | None


def read_block(final_text: str, tag: str) -> Any:
    """The JSON of the last ``<tag>`` block; Unreadable without one."""
    blocks = re.findall(rf"<{tag}>(.*?)</{tag}>", final_text, re.DOTALL | re.IGNORECASE)
    if not blocks:
        raise Unreadable(f"no <{tag}> block in the final message")
    text = blocks[-1].strip()
    if fence := _FENCE_RE.match(text):
        text = fence[1].strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise Unreadable(f"the <{tag}> block is not valid JSON: {exc}") from None


def _ignore(_event: AgentEvent) -> None:
    pass


def ask[T](
    runner: AgentRunner,
    policy: AgentPolicy,
    prompt: Callable[[str | None], str],
    read: Callable[[str], T],
    *,
    unreadable: str,
    max_tokens: int | None,
    max_turns: int = PLANNER_MAX_TURNS,
    cancel: threading.Event,
    model: str | None = None,
    on_raw: RawCallback | None = None,
) -> Answer[T]:
    """Run ``prompt(None)`` and ``read`` its final text; when that raises Unreadable, once more
    with ``prompt(reason)``, then the error is ``unreadable``. Raises only what ``runner.run``
    raises."""
    results: list[RunResult] = []
    final: list[str] = []

    def finish(error: str | None, value: T | None = None) -> Answer[T]:
        costs = [r.cost_micro_usd for r in results if r.cost_micro_usd is not None]
        return Answer(
            value=value,
            outcome=results[-1].outcome,
            error=error,
            attempts=len(results),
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

    reason: str | None = None
    for _attempt in range(2):
        left = None
        if max_tokens is not None:
            used = sum(
                weighted_tokens(r.input_tokens, r.output_tokens, r.cache_read_tokens)
                for r in results
            )
            if used >= max_tokens:
                return finish(f"budget used up: {used:,} of {max_tokens:,} weighted tokens")
            left = max_tokens - used
        final.clear()
        result = runner.run(
            prompt(reason),
            policy,
            Budget(max_turns=max_turns, max_usd=None, max_tokens=left),
            model=model,
            on_event=_ignore,
            on_raw=capture,
            cancel=cancel,
        )
        results.append(result)
        if result.outcome is not Outcome.COMPLETED:
            detail = f": {result.error}" if result.error else ""
            return finish(f"planner run ended: {result.outcome.value}{detail}")
        try:
            return finish(None, read(final[-1] if final else result.summary))
        except Unreadable as exc:
            reason = str(exc)
    return finish(unreadable)

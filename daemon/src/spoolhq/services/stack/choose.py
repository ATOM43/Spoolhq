"""``ensure_stack()``: the stored choice, or one read-only agent run that makes it."""

import hashlib
import json
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

import spoolhq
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
from spoolhq.services.context import (
    ContextError,
    escape_closing_tag,
    render_template,
    template_text,
)
from spoolhq.services.projects import Project, run_data_dir, spec_text
from spoolhq.services.stack.choice import (
    Choice,
    PlannedStack,
    StackError,
    check_choosable,
    planned_stack,
    read_choice,
    write_choice,
)
from spoolhq.services.stack.new_stack import Line, NewStack, missing_programs
from spoolhq.services.templates import TemplateContract, TemplateError, builtin_contracts

STACK_TEMPLATE = "stack.md.j2"
STACK_MAX_TURNS = 5
ATTEMPTS = 2
MAX_SHOWN = 80
Contracts = Sequence[tuple[str, TemplateContract]]


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    template: str | None
    reason: Line
    stack: NewStack | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        if self.template is not None and self.stack is not None:
            raise ValueError("give a template or a stack, not both")
        return self


@dataclass(frozen=True)
class StackResult:
    """What the agent run did; ``answer`` is None with an ``error``."""

    answer: _Answer | None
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
    run: StackResult | None = None
    """The agent run, when one was needed."""
    reused: str | None = None


def _ignore(_event: AgentEvent) -> None:
    pass


def check_answer(text: str, names: Sequence[str]) -> tuple[_Answer | None, list[str]]:
    """The answer in the agent's final message, or what is wrong with it."""
    # Half a surrogate pair can't be written to a file.
    parts = text.encode("utf-8", "replace").decode("utf-8").split("<stack>")
    if len(parts) != 2 or parts[1].count("</stack>") != 1:
        return None, ["the final message must have exactly one <stack>…</stack> block"]
    try:
        answer = _Answer.model_validate_json(parts[1].partition("</stack>")[0].strip())
    except ValidationError as exc:
        return None, [
            f"<stack> {'.'.join(map(str, error['loc']))[:MAX_SHOWN]}: {error['msg']}"
            for error in exc.errors()
        ]
    if answer.template is not None and answer.template not in names:
        shown = repr(answer.template[:MAX_SHOWN])
        return None, [f"<stack> template: {shown} is not one of {', '.join(names)}, or null"]
    return answer, []


def _prompt(spec: str, contracts: Contracts, errors: Sequence[str]) -> str:
    def esc(text: str) -> str:
        return escape_closing_tag(text, "templates")

    variables = {
        "spec": escape_closing_tag(spec, "spec"),
        "templates": [
            {
                "name": name,
                "summary": esc(contract.summary or ""),
                "description": esc(contract.description),
            }
            for name, contract in contracts
        ],
        "previous_errors": list(errors) or None,
    }
    return render_template(STACK_TEMPLATE, variables)[0]


def _choose(
    settings: Project,
    runner: AgentRunner,
    prompt: Callable[[Sequence[str]], str],
    names: Sequence[str],
    *,
    home: Path,
    cancel: threading.Event,
    on_raw: RawCallback | None,
    on_event: EventCallback,
    on_retry: Callable[[], None] | None,
) -> StackResult:
    policy = AgentPolicy.read_only_for(settings.repo_path, home, role="planner")
    if refused := repo_settings_refusal(runner, settings.repo_path):
        raise StackError(refused)
    limit = settings.agents.budget_per_ticket
    cap = limit.tokens if limit is not None else None
    results: list[RunResult] = []
    final: list[str] = []
    errors: list[str] = []

    def finish(error: str | None, answer: _Answer | None = None) -> StackResult:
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
            return finish(f"stack choice: budget used up: {used:,} of {cap:,} weighted tokens")
        if attempt > 0 and on_retry is not None:
            on_retry()
        final.clear()
        left = None if cap is None else cap - used
        result = runner.run(
            prompt(errors),
            policy,
            Budget(max_turns=STACK_MAX_TURNS, max_usd=None, max_tokens=left),
            on_event=on_event,
            on_raw=capture,
            cancel=cancel,
        )
        results.append(result)
        if cancel.is_set():  # also just after the agent's last word: nothing is written
            return finish("stack choice ended: cancelled")
        if result.outcome is not Outcome.COMPLETED:
            detail = f": {result.error}" if result.error else ""
            return finish(f"stack choice ended: {result.outcome.value}{detail}")
        answer, errors = check_answer(final[-1] if final else result.summary, names)
        if answer is not None:
            return finish(None, answer)
    return finish("stack choice invalid: " + "; ".join(errors))


def _programs_error(stack: PlannedStack) -> str | None:
    """Why the new stack can't be set up on this computer."""
    if stack.choice.stack is None:
        return None
    missing = missing_programs(stack.choice.stack, stack.settings.repo_path)
    if not missing:
        return None
    are = "which isn't" if len(missing) == 1 else "which aren't"
    return f"This stack needs {' and '.join(missing)}, {are} installed"


def ensure_stack(
    settings: Project,
    runner: AgentRunner,
    *,
    projects_dir: Path,
    home: Path,
    cancel: threading.Event,
    on_raw: RawCallback | None = None,
    on_event: EventCallback = _ignore,
    on_retry: Callable[[], None] | None = None,
) -> StackStep:
    """The stack for a project without commands: the stored one while the spec, the
    prompt and the templates are the same, else the agent's choice, which is stored.
    Raises StackError when none can be chosen, before an agent starts."""
    check_choosable(settings, projects_dir=projects_dir)
    workspace = run_data_dir(settings.name, projects_dir)
    spec = spec_text(settings.name, projects_dir=projects_dir) or ""
    try:
        contracts = builtin_contracts()
        source = template_text(STACK_TEMPLATE)
    except (TemplateError, ContextError, OSError, UnicodeDecodeError) as exc:
        raise StackError(str(exc)) from exc
    listed = [[name, contract.model_dump(mode="json")] for name, contract in contracts]
    inputs = hashlib.sha256(json.dumps([spec, source, listed]).encode("utf-8")).hexdigest()
    stored = read_choice(workspace)
    if stored is not None and stored.inputs == inputs:
        stack = planned_stack(settings, stored)
        if error := _programs_error(stack):
            return StackStep(error=error)
        return StackStep(stack=stack, reused="unchanged, reused")
    result = _choose(
        settings,
        runner,
        lambda errors: _prompt(spec, contracts, errors),
        [name for name, _ in contracts],
        home=home,
        cancel=cancel,
        on_raw=on_raw,
        on_event=on_event,
        on_retry=on_retry,
    )
    if result.answer is None:
        return StackStep(error=result.error, run=result)
    reason = result.answer.reason
    if result.answer.template is None and result.answer.stack is None:
        error = (
            f"No built-in template fits this spec: {reason.rstrip('.')}. "
            "SpoolHQ can set up Python, Node and Rust projects itself; "
            "for anything else, set the commands in project.yaml"
        )
        return StackStep(error=error, run=result)
    choice = Choice(
        template=result.answer.template,
        stack=result.answer.stack,
        version=spoolhq.__version__,
        reason=reason,
        inputs=inputs,
    )
    stack = planned_stack(settings, choice)
    if error := _programs_error(stack):
        return StackStep(error=error, run=result)
    write_choice(workspace, choice)
    return StackStep(stack=stack, run=result)

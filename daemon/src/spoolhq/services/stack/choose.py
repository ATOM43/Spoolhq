"""``ensure_stack()``: the stored choice, or one read-only agent run that makes it."""

import hashlib
import json
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

import spoolhq
from spoolhq.services.agents import AgentRunner
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.context import (
    ContextError,
    escape_closing_tag,
    render_template,
    template_text,
)
from spoolhq.services.projects import Project, run_data_dir, spec_text
from spoolhq.services.stack.asking import MAX_SHOWN, StackStep, ask_agent, ignore, read_block
from spoolhq.services.stack.choice import (
    Choice,
    PlannedStack,
    StackError,
    can_choose,
    check_choosable,
    planned_stack,
    read_choice,
    write_choice,
)
from spoolhq.services.stack.existing import missing_error
from spoolhq.services.stack.new_stack import Line, NewStack, stack_programs
from spoolhq.services.stack.packages import ensure_packages
from spoolhq.services.templates import TemplateContract, TemplateError, builtin_contracts

STACK_TEMPLATE = "stack.md.j2"
STACK_MAX_TURNS = 5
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


def check_answer(text: str, names: Sequence[str]) -> tuple[_Answer | None, list[str]]:
    """The answer in the agent's final message, or what is wrong with it."""
    answer, errors = read_block(text, "stack", _Answer)
    if answer is None:
        return None, errors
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


def _programs_error(stack: PlannedStack) -> str | None:
    """Why the new stack can't be set up on this computer."""
    new = stack.choice.stack
    return missing_error(stack_programs(new), stack.settings.repo_path) if new else None


def ensure_stack(
    settings: Project,
    runner: AgentRunner,
    *,
    projects_dir: Path,
    home: Path,
    cancel: threading.Event,
    on_raw: RawCallback | None = None,
    on_event: EventCallback = ignore,
    on_retry: Callable[[], None] | None = None,
) -> StackStep:
    """The stack for a project without commands: the stored one while the spec, the
    prompt and the templates are the same, else the agent's choice, which is stored.
    For existing code, what its first ticket sets up (``ensure_packages``).
    Raises StackError when none can be chosen, before an agent starts."""
    check_choosable(settings, projects_dir=projects_dir)
    if not can_choose(settings):
        return ensure_packages(
            settings,
            runner,
            projects_dir=projects_dir,
            home=home,
            cancel=cancel,
            on_raw=on_raw,
            on_event=on_event,
            on_retry=on_retry,
        )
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
    result = ask_agent(
        settings,
        runner,
        lambda errors: _prompt(spec, contracts, errors),
        lambda text: check_answer(text, [name for name, _ in contracts]),
        what="stack choice",
        turns=STACK_MAX_TURNS,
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

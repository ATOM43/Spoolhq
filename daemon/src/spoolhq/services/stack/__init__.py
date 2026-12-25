"""The stack of a project that has none: which built-in template it is built on.

``can_choose`` says whether a project is empty enough. ``ensure_stack`` has a read-only
agent choose a template from the spec and keeps the choice in ``.spoolhq/stack.json``;
planning then works with ``PlannedStack.settings``, the settings as they will be after
approval. ``apply_stack`` puts the template into the repository, or changes nothing. The
only thing used from the agent's answer is a built-in template's name. This package may
import ``services.agents``, ``services.context``, ``services.git``, ``services.projects``
and ``services.templates``. See ``docs/planner.md``.
"""

from spoolhq.services.stack.apply import apply_stack
from spoolhq.services.stack.choice import (
    STACK_FILE,
    Choice,
    PlannedStack,
    StackError,
    can_choose,
    check_choosable,
    no_commands_reason,
    planned_stack,
    read_choice,
)
from spoolhq.services.stack.choose import STACK_MAX_TURNS, StackResult, StackStep, ensure_stack

__all__ = [
    "STACK_FILE",
    "STACK_MAX_TURNS",
    "Choice",
    "PlannedStack",
    "StackError",
    "StackResult",
    "StackStep",
    "apply_stack",
    "can_choose",
    "check_choosable",
    "ensure_stack",
    "no_commands_reason",
    "planned_stack",
    "read_choice",
]

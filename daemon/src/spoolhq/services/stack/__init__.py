"""The stack of a project that has none: a built-in template, or a new stack. And the setup
of existing code that has no test command.

``can_choose`` says whether a project is empty enough. ``ensure_stack`` has a read-only
agent choose from the spec and keeps the choice in ``.spoolhq/stack.json``; planning then
works with ``PlannedStack.settings``, the settings as they will be after approval.
``apply_stack`` puts the template into the repository, or sets a new stack's commands and
writes ``.spoolhq/setup.json``, or changes nothing. ``planner_files`` is what the planner
reads until then: the project with the template already in it. From the agent's answer only
a built-in template's name, or languages and package names, are used; never a command or a
program. In existing code ``existing.py`` finds the languages and the commands that are missing,
and ``packages.py`` has the agent name only the packages to add.
This package may import ``services.agents``, ``services.context``, ``services.gates``,
``services.git``, ``services.projects`` and ``services.templates``. See ``docs/planner.md``.
"""

from spoolhq.services.stack.apply import apply_stack, stack_files
from spoolhq.services.stack.asking import StackResult, StackStep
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
    setup_refusal,
    still_fits,
)
from spoolhq.services.stack.choose import STACK_MAX_TURNS, ensure_stack
from spoolhq.services.stack.existing import SETUP_COMMANDS, CodeStack, code_scope, find_justfile
from spoolhq.services.stack.new_stack import (
    LABELS,
    MANIFEST_NAMES,
    Language,
    NewStack,
    setup_scope,
)
from spoolhq.services.stack.setup import (
    SETUP_FILE,
    Setup,
    confirmed_setup,
    read_setup,
    waiting_commands,
)
from spoolhq.services.stack.view import PlannerFiles, added_files, planner_files

__all__ = [
    "added_files",
    "LABELS",
    "MANIFEST_NAMES",
    "SETUP_COMMANDS",
    "SETUP_FILE",
    "STACK_FILE",
    "STACK_MAX_TURNS",
    "Choice",
    "Language",
    "NewStack",
    "PlannedStack",
    "PlannerFiles",
    "StackError",
    "StackResult",
    "Setup",
    "StackStep",
    "apply_stack",
    "can_choose",
    "check_choosable",
    "ensure_stack",
    "no_commands_reason",
    "planned_stack",
    "planner_files",
    "read_choice",
    "confirmed_setup",
    "read_setup",
    "setup_scope",
    "stack_files",
    "setup_refusal",
    "still_fits",
    "CodeStack",
    "code_scope",
    "find_justfile",
    "waiting_commands",
]

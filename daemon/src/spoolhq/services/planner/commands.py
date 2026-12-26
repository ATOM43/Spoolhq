"""Commands a "Done when" item names that nobody runs.

Only code spans that start with a task runner are looked at: what ``just screenshots`` does
is up to the project, and only its declared commands are run by a gate or allowed for the
implementer. Any other command, such as ``uv run sim import``, a test can run.
"""

import re
import shlex
from collections.abc import Iterable, Sequence

from spoolhq.services.projects import Commands
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket

_SPAN_RE = re.compile(r"`([^`]++)`")
_NEXT_COMMAND_RE = re.compile(r"&&|[;|\n]")
_NAME_RE = re.compile(r"[\w./:@%+-]+")
_RUNNERS = (("just",), ("make",), ("task",), ("npm", "run"), ("pnpm", "run"), ("yarn", "run"))
_MAX_NAME = 80


def _words(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def declared_commands(commands: Commands) -> list[str]:
    return list(dict.fromkeys(c for c in commands.model_dump().values() if c))


def unrunnable_commands(text: str, declared: Iterable[str]) -> list[str]:
    """The task runner commands in ``text``'s code spans that aren't ``declared``, each as the
    runner and the name. A declared one may have further arguments."""
    known = [_words(command) for command in declared]
    found: list[str] = []
    for span in _SPAN_RE.findall(text):
        for command in _NEXT_COMMAND_RE.split(span):
            words = command.split()
            runner = next((r for r in _RUNNERS if tuple(words[: len(r)]) == r), None)
            if runner is None:
                continue
            name = next((w for w in words[len(runner) :] if not w.startswith("-")), "")
            if not _NAME_RE.fullmatch(name) or any(words[: len(k)] == k for k in known):
                continue
            found.append(" ".join([*runner, name[:_MAX_NAME]]))
    return list(dict.fromkeys(found))


def unrunnable_items(items: Sequence[str], declared: Iterable[str]) -> list[str]:
    """``item 3 names "just screenshots", which …`` for each such command."""
    known = list(declared)
    return [
        f'item {number} names "{command}", which no gate runs and the implementer may not run;'
        " name what a test or the diff can show instead"
        for number, text in enumerate(items, 1)
        for command in unrunnable_commands(text, known)
    ]


def unrunnable_warnings(drafts: Iterable[Ticket], commands: Commands) -> list[PlanProblem]:
    """An ``unrunnable_command`` for each one a draft's items name, as the file is now."""
    declared = declared_commands(commands)
    return [
        PlanProblem("unrunnable_command", (ticket.id,), f"{ticket.id} {problem}")
        for ticket in drafts
        for problem in unrunnable_items([item.text for item in ticket.done_when], declared)
    ]

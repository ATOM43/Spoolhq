"""How each "Done when" item is proved: ``check: diff`` or ``check: gate:<name>``.

An item is reviewable only if reading the change and the repository shows it holds
(``diff``), or a gate that runs a command checks it (``gate:<name>``, one the project
declares). The planner says which; code checks that the answer is one of the two, that
a named gate exists, and that the item isn't about text no change can show. That last
check is a short list of names, never a reading of the prose.

In a ticket file the check ends the item's line as ``<!-- check: diff -->``. An item
with no marker predates the rule: it is read as ``diff`` and reported as unvalidated,
never blocked.
"""

from collections.abc import Collection, Iterator, Sequence

from spoolhq.services.notes import ROOT, NotesHome
from spoolhq.services.projects import Project
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket

DIFF = "diff"
GATE = "gate:"
CHECK_VALUES = "`diff` or `gate:<name>`"

# What an item may never rest on, whatever its check, compared case-insensitively.
# SpoolHQ writes the files of its ``NotesHome`` at merge, so the implementer never does.
# The agent's own word about its work, not the code.
_AGENT_WORDS = ("run note", "agent's report", "agent’s report")


def marker(check: str) -> str:
    """The text that ends an item's line in a ticket file."""
    return f" <!-- check: {check} -->"


def declared_gates(project: Project) -> tuple[str, ...]:
    """The gates that run for ``project``, in the order they run: the command gates whose
    command is set (``smoke`` only while enabled), then the built-in ones (``file_size``
    only with a line limit)."""
    commands = {name for name, command in project.commands.model_dump().items() if command}
    gates = ["install"] if "install" in commands else []
    gates += ["format"] if commands & {"format", "format_check"} else []
    gates += [name for name in ("lint", "test") if name in commands]
    gates += ["smoke"] if "smoke" in commands and project.gates.smoke.enabled else []
    gates.append("acceptance")
    gates += ["file_size"] if project.gates.max_file_lines else []
    return (*gates, "test_guard", "secret_scan")


def check_problem(check: str | None, gates: Collection[str]) -> str | None:
    """Why ``check`` isn't a valid answer for a project with ``gates``, or None."""
    if not check:
        return f"no check; give {CHECK_VALUES}"
    if check == DIFF:
        return None
    if check.startswith(GATE):
        if check.removeprefix(GATE) in gates:
            return None
        return (
            f"`{check}` names a gate this project does not declare;"
            f" its gates are {', '.join(gates)}"
        )
    return f"`{check}` is not {CHECK_VALUES}"


def unreviewable(text: str, home: NotesHome = ROOT) -> str | None:
    """Why no change can show ``text`` holds, when it names one of a short list of files
    and words; None otherwise. A backstop for one measured failure, not a prose matcher."""
    folded = text.casefold()
    for name in (home.progress, home.decisions, f"{home.decisions_dir}/"):
        if name.casefold() in folded:
            return (
                f"names {name}, which SpoolHQ writes at merge, so the change can't show it;"
                " check the behaviour it records instead, or drop the item"
            )
    for words in _AGENT_WORDS:
        if words in folded:
            return f"rests on the {words}, not on the code; check the code instead"
    return None


def _failures(
    items: Sequence[tuple[str, str | None]], gates: Collection[str], home: NotesHome
) -> Iterator[tuple[int, str]]:
    """``(index, 'item N "text": why')`` for each ``(text, check)`` that fails a rule."""
    for index, (text, check) in enumerate(items):
        why = [w for w in (check_problem(check, gates), unreviewable(text, home)) if w]
        if why:
            yield index, f'item {index + 1} "{text}": {"; ".join(why)}'


def item_problems(
    items: Sequence[tuple[str, str | None]], gates: Collection[str], home: NotesHome = ROOT
) -> list[str]:
    """``item N "text": why`` for each ``(text, check)`` that fails either rule."""
    return [problem for _, problem in _failures(items, gates, home)]


def check_problems(
    tickets: Sequence[Ticket], gates: Collection[str], home: NotesHome = ROOT
) -> list[PlanProblem]:
    """An ``invalid_check`` problem for each open ticket item that carries a check marker
    and fails a rule. These block approval; unmarked items are ``unvalidated_checks``."""
    return [
        PlanProblem("invalid_check", (ticket.id,), f"{ticket.id} {problem}")
        for ticket in tickets
        if ticket.meta.status != "done"
        for items in [[(item.text, item.check) for item in ticket.done_when]]
        for index, problem in _failures(items, gates, home)
        if items[index][1] is not None
    ]


def unvalidated_warning(tickets: Sequence[Ticket]) -> list[PlanProblem]:
    """One ``unvalidated_checks`` warning naming every open ticket with an item that has
    no check marker: those items are read as ``diff`` and were never validated."""
    ids = tuple(
        ticket.id
        for ticket in tickets
        if ticket.meta.status != "done" and any(item.check is None for item in ticket.done_when)
    )
    if not ids:
        return []
    message = (
        f"{', '.join(ids)}: some 'Done when' items say nothing about how they are checked,"
        " so they are read as checked by the diff and were not validated; re-plan to bring"
        " the plan onto the new format"
    )
    return [PlanProblem("unvalidated_checks", ids, message)]

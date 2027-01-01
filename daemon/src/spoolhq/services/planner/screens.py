"""Which ticket builds which screen of the UI spec, and which one the app's shell.

Decided from the tickets' ``screens`` and ``ui_shell`` alone, never from their prose:
``assign_screens`` on the planner's answer, ``unknown_screens`` and ``screen_warnings`` on
the draft and ``UI.md`` as they are later. Pure; screen ids are untrusted.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from spoolhq.core.ids import brief_kind
from spoolhq.services.planner.model import PlannedTicket
from spoolhq.services.planner.setup import behind
from spoolhq.services.scheduler import PlanProblem
from spoolhq.services.tickets import Ticket
from spoolhq.services.uispec import UiSpec, quote


@dataclass(frozen=True)
class Assigned:
    """The planner's tickets with what code could fix, and what it couldn't."""

    tickets: tuple[PlannedTicket, ...]
    fixed: tuple[str, ...] = ()
    """One line per fix."""
    errors: tuple[str, ...] = ()
    uncovered: tuple[str, ...] = ()
    """The new and changed screens that no ticket names."""


def _open(tickets: Sequence[Ticket]) -> list[Ticket]:
    return [ticket for ticket in tickets if ticket.meta.status != "done"]


def _uncovered(spec: UiSpec, named: Collection[str]) -> tuple[str, ...]:
    return tuple(s.id for s in spec.screens if s.status != "existing" and s.id not in named)


def builds_screens(ticket: Ticket) -> bool:
    """Whether the ticket's ``screens`` are its work. A bug's only say where the bug shows."""
    return brief_kind(ticket.meta.feature or "") == "feature"


def uncovered_error(screens: Sequence[str]) -> str:
    listed = ", ".join(map(quote, screens))
    return f"no ticket names {listed} in its `screens`; add each to the ticket that builds it"


def assign_screens(
    planned: Sequence[PlannedTicket],
    kept: Sequence[Ticket],
    spec: UiSpec | None,
    setup: str | None = None,
    *,
    bug: bool = False,
) -> Assigned:
    """Check ``planned`` together with the ``kept`` tickets that aren't done, which are never
    changed. ``setup`` is the planned ticket that sets a new stack up. Without a ``spec``
    both fields are cleared. The tickets of a ``bug`` keep the ``existing`` screens they name."""
    if spec is None:
        cleared = {"screens": (), "ui_shell": False}
        return Assigned(tuple(ticket.model_copy(update=cleared) for ticket in planned))
    status = {screen.id: screen.status for screen in spec.screens}
    shell = spec.shell.status if spec.shell else "existing"
    open_ = _open(kept)
    tickets: list[PlannedTicket] = []
    fixed: list[str] = []
    errors: list[str] = []
    for ticket in planned:
        if unknown := [quote(screen) for screen in ticket.screens if screen not in status]:
            known = ", ".join(status) or "no screens"
            errors.append(
                f"{ticket.id}: unknown screen {', '.join(unknown)}; the UI spec has: {known}"
            )
        there = [s for s in ticket.screens if status.get(s) == "existing" and not bug]
        fixed += [
            f"{ticket.id}: {quote(s)} exists already, removed from its screens" for s in there
        ]
        if ticket.ui_shell and shell == "existing":
            fixed.append(f"{ticket.id}: the app shell exists already, removed its ui_shell")
        ticket = ticket.model_copy(
            update={
                "screens": tuple(s for s in ticket.screens if s not in there),
                "ui_shell": ticket.ui_shell and shell != "existing",
            }
        )
        if ticket.id == setup and (ticket.screens or ticket.ui_shell):
            errors.append(
                f"{ticket.id}: sets the project up, so it can't have `screens` or `ui_shell`;"
                " give them to a later ticket"
            )
        tickets.append(ticket)
    builders = [ticket.id for ticket in tickets if ticket.ui_shell]
    already = [ticket.id for ticket in open_ if ticket.meta.ui_shell]
    if shell != "existing" and not builders + already:
        errors.append(
            f"the app shell is {shell}, but no ticket builds it;"
            " set `ui_shell` to true on exactly one ticket"
        )
    elif builders and already:
        errors.append(
            f"{', '.join(builders)}: {already[0]}, a kept ticket, builds the app shell already;"
            " no new ticket may have `ui_shell`"
        )
    elif len(builders) > 1:
        errors.append(
            f"{', '.join(builders)}: only one ticket builds the app shell;"
            " set `ui_shell` to true on exactly one"
        )
    elif shell == "new" and len(builders + already) == 1:
        _wait_for_shell(tickets, open_, (builders + already)[0], fixed, errors)
    named = {s for ticket in tickets for s in ticket.screens}
    named |= {s for ticket in open_ if builds_screens(ticket) for s in ticket.meta.screens}
    return Assigned(tuple(tickets), tuple(fixed), tuple(errors), _uncovered(spec, named))


def _wait_for_shell(
    tickets: list[PlannedTicket],
    kept: Sequence[Ticket],
    builder: str,
    fixed: list[str],
    errors: list[str],
) -> None:
    """Make every planned ticket with screens depend on ``builder``, directly or not."""
    needs = {ticket.id: set(ticket.meta.depends_on) for ticket in kept}
    needs |= {ticket.id: set(ticket.depends_on) for ticket in tickets}
    for index, ticket in enumerate(tickets):
        if not ticket.screens or ticket.id in behind(needs, builder):
            continue
        if builder in behind(needs, ticket.id):
            errors.append(
                f"{ticket.id}: has screens, so it must depend on {builder}, which builds the app"
                f" shell, but {builder} depends on {ticket.id}"
            )
            continue
        needs[ticket.id].add(builder)
        update = {"depends_on": (*ticket.depends_on, builder)}
        tickets[index] = ticket.model_copy(update=update)
        fixed.append(f"{ticket.id} now depends on {builder}, which builds the app shell")


def unknown_screens(tickets: Sequence[Ticket], spec: UiSpec) -> list[PlanProblem]:
    """An ``unknown_screen`` problem for each screen of an open ticket that isn't in
    ``spec``. These block approval."""
    known = {screen.id for screen in spec.screens}
    return [
        PlanProblem(
            "unknown_screen",
            (ticket.id,),
            f"{ticket.id} names the screen {quote(screen)}, which UI.md doesn't have."
            " Fix the id in the ticket file, or generate the plan again",
        )
        for ticket in _open(tickets)
        for screen in ticket.meta.screens
        if screen not in known
    ]


def screen_warnings(
    tickets: Sequence[Ticket], spec: UiSpec, done_before: Collection[str]
) -> list[PlanProblem]:
    """One ``uncovered_screens`` for the plan, and ``ui_shell`` for a shell that isn't built
    exactly once or that a ticket with screens doesn't wait for. These never block approval.
    A ticket done since the plan was made still counts, unlike those ``done_before``."""
    counted = [t for t in tickets if t.id not in done_before and builds_screens(t)]
    warnings: list[PlanProblem] = []
    if missing := _uncovered(spec, {s for ticket in counted for s in ticket.meta.screens}):
        message = f"No ticket builds: {', '.join(missing)}"
        warnings.append(PlanProblem("uncovered_screens", (), message))
    if spec.shell is None or spec.shell.status == "existing":
        return warnings
    builders = [ticket for ticket in counted if ticket.meta.ui_shell]
    ids = tuple(ticket.id for ticket in builders)
    if not builders:
        message = (
            f"No ticket builds the app shell, which is {spec.shell.status} in UI.md."
            " Set ui_shell: true in one ticket file"
        )
        warnings.append(PlanProblem("ui_shell", (), message))
    elif len(builders) > 1:
        message = f"{', '.join(ids)}: more than one ticket builds the app shell"
        warnings.append(PlanProblem("ui_shell", ids, message))
    elif spec.shell.status == "new" and builders[0].meta.status != "done":
        open_ = _open(tickets)
        waiting = behind({t.id: set(t.meta.depends_on) for t in open_}, ids[0])
        warnings += [
            PlanProblem(
                "ui_shell",
                (ticket.id,),
                f"{ticket.id} has screens but doesn't depend on {ids[0]}, which builds the app"
                f" shell; add {ids[0]} to its depends_on",
            )
            for ticket in open_
            if ticket.meta.screens and ticket.id not in waiting
        ]
    return warnings

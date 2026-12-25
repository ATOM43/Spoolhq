"""What changed from one UI spec to the next, matching screens by id. No text is compared."""

from collections.abc import Collection
from dataclasses import dataclass

from spoolhq.services.uispec.model import Screen, Shell, UiSpec, quote


@dataclass(frozen=True)
class Change:
    text: str
    unexplained: bool = False
    """A screen is gone although a source file of it is still there, and nothing says why."""


def _covered(route: str | None, explained: Collection[str]) -> bool:
    """Whether ``explained`` has ``route``; a nested one (``runs``) covers ``/p/:id/runs``."""
    if route is None:
        return False
    return any(
        known.strip("/") == route.strip("/")
        or (not known.startswith("/") and route.endswith(f"/{known}"))
        for known in explained
    )


def _status_and_sources(where: str, last: Shell | Screen, new: Shell | Screen) -> list[Change]:
    changes = []
    if (last.status, new.status) == ("new", "existing"):
        changes.append(Change(f"{where} has been built since"))
    elif last.status != new.status:
        changes.append(Change(f"{where} is {new.status} now, was {last.status}"))
    if "new" in (last.status, new.status):  # a new one has no source files to compare
        return changes
    old, now = ({source.path for source in part.sources} for part in (last, new))
    parts = [
        f"{what}: {', '.join(map(quote, sorted(paths)))}"
        for what, paths in (("added", now - old), ("no longer listed", old - now))
        if paths
    ]
    if parts:
        changes.append(Change(f"{where} has other source files, {'; '.join(parts)}"))
    return changes


def compare_specs(
    last: UiSpec, new: UiSpec, files: Collection[str] = (), explained: Collection[str] = ()
) -> tuple[Change, ...]:
    """The changes from ``last`` to ``new``: the shell, the last spec's screens in its
    order, then the added ones. ``files`` are the repository's tracked files, ``explained``
    the routes that the new spec's author said are no screen of their own."""
    changes = []
    if last.shell and new.shell:
        changes += _status_and_sources("the shell", last.shell, new.shell)
    screens = {screen.id: screen for screen in new.screens}
    for screen in last.screens:
        where, now = f"screen '{screen.id}'", screens.get(screen.id)
        if now is None:
            text = f"{where} (route {screen.route or 'none'}) is gone"
            left = next((s.path for s in screen.sources if s.path in files), None)
            if left:
                text += f", its source file {quote(left)} is still there"
            missing = left is not None and not _covered(screen.route, explained)
            changes.append(Change(text, missing))
            continue
        if now.route != screen.route:
            text = f"{where} has the route {now.route or 'none'} now, was {screen.route or 'none'}"
            changes.append(Change(text))
        changes += _status_and_sources(where, screen, now)
    known = {screen.id for screen in last.screens}
    changes += [
        Change(f"screen '{s.id}' is there for the first time")
        for s in new.screens
        if s.id not in known
    ]
    return tuple(changes)

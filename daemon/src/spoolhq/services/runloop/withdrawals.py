"""Acceptance cases withdrawn from a run because a case rule refuses them (T94).

``acceptance.withdraw`` decides which; here they are recorded, one ``acceptance.withdrawn``
event per case and reason and run, and read back for the merge's event, ``spool runs show``
and the unattended summary. Names and reasons are untrusted text: one printable line each.
"""

from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from spoolhq.services.runloop.model import record_phase
from spoolhq.services.runs import EventKind, RunLog

ALL = 100_000
LISTED = 50
"""The most withdrawals one event lists, each cut by ``brief``: an event holds 128 KiB."""


def one_line(text: str, limit: int) -> str:
    """Untrusted ``text`` as one printable line of at most ``limit`` characters."""
    text = "".join(c for c in " ".join(text.split()) if c.isprintable())
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass(frozen=True)
class Withdrawn:
    case: str
    item: int
    """The "Done when" item it checks; the reviewer judges it unless something else proves it."""
    reason: str
    user_edited: bool
    """The file is not exactly as SpoolHQ wrote it."""

    @classmethod
    def of(cls, case: str, item: int, reason: str, *, user_edited: bool) -> "Withdrawn":
        return cls(one_line(case, 200), item, one_line(reason, 500), user_edited)

    def brief(self) -> dict[str, Any]:
        """Short enough that ``LISTED`` of them fit in one event or prompt."""
        return {
            "case": one_line(self.case, 80),
            "item": self.item,
            "reason": one_line(self.reason, 200),
        }


def run_withdrawn(run_log: RunLog, run_id: int) -> list[Withdrawn]:
    """The run's, oldest first."""
    events = run_log.events_since(0, run_id=run_id, limit=ALL)
    return [
        Withdrawn(**{key: e.payload[key] for key in ("case", "item", "reason", "user_edited")})
        for e in events
        if e.kind is EventKind.ACCEPTANCE_WITHDRAWN
    ]


def record_withdrawn(
    run_log: RunLog, run_id: int, ticket_id: str, found: Collection[Withdrawn]
) -> None:
    """An event and a phase line for each of ``found`` the run has none for yet."""
    if not found:
        return
    known = {(w.case, w.item, w.reason) for w in run_withdrawn(run_log, run_id)}
    for w in found:
        if (w.case, w.item, w.reason) in known:
            continue
        known.add((w.case, w.item, w.reason))
        payload = {"ticket": ticket_id, **asdict(w)}
        run_log.append_event(run_id, EventKind.ACCEPTANCE_WITHDRAWN, payload)
        text = f'{ticket_id} · acceptance · withdrew "{w.case}": {w.reason}'
        record_phase(run_log, run_id, "acceptance", text)


def describe_withdrawn(found: Sequence[Withdrawn]) -> list[str]:
    """The lines ``spool runs show`` prints."""
    if not found:
        return []
    lines = ["Withdrawn acceptance cases (the reviewer judges their items):"]
    for w in found:
        edited = " · in a file a person edited" if w.user_edited else ""
        lines.append(f'  case "{w.case}" (item {w.item}): {w.reason}{edited}')
    return lines

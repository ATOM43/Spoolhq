"""What the block resolver did to a ticket (T95), read back from the run log.

Every time it acts it leaves one ``resolution`` event: the block, its fingerprint, and
either each change with its text before and after, or why nothing changed. A ticket with
an ``applied`` one is resolver-touched for the rest of its life, whatever run it is in.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from spoolhq.services.runs import (
    REJECTED_BY_USER,
    UNBLOCKED_BY_USER,
    Attempt,
    AttemptStatus,
    EventKind,
    RunLog,
)

ResolutionStatus = Literal["applied", "declined", "refused", "failed"]
"""``refused``: code turned its answer down; ``failed``: it gave none."""
TOUCHED = "Changed by SpoolHQ's resolver"
NOTE = "unblock note"
"""``Change.what`` of a note to the implementer, which changes no file."""
SENT_BACK = "work sent back"
"""``Change.what`` of a note on what is left to do (T129): the ticket itself stays as it is."""
FROM_RESOLVER = "SpoolHQ's resolver, an agent and not the user,"
ALL = 100_000


@dataclass(frozen=True)
class Change:
    what: str
    """``item 3``, ``case "rows link"``, ``unblock note`` or ``work sent back``."""
    before: str | None
    after: str | None
    """``None``: withdrawn."""


@dataclass(frozen=True)
class Resolution:
    run_id: int
    attempt: int
    """The attempt whose failure blocked the ticket."""
    status: ResolutionStatus
    fingerprint: str
    block: str
    """Why the ticket was blocked."""
    reason: str
    """The resolver's reason, or why its answer was refused."""
    changes: tuple[Change, ...]
    commit: str | None
    """Its own commit on the ticket's branch; none for a note, which changes no file."""
    ignored: tuple[str, ...]
    """What code ignored in its answer: a stated verdict."""
    detail: str | None = None
    """What exactly the gates failed on (T127); None for a failure without gate output."""

    @property
    def sent_back(self) -> bool:
        return self.status == "applied" and self.changes[0].what == SENT_BACK

    @property
    def touched(self) -> bool:
        """It changed or completed what was asked; sending the work back doesn't (T129)."""
        return self.status == "applied" and not self.sent_back

    @property
    def summary(self) -> str:
        """``changed item 3``, ``sent the work back``, ``declined``, ``refused: …``."""
        if self.sent_back:
            return "sent the work back"
        if self.status == "applied":
            return "changed " + ", ".join(change.what for change in self.changes)
        return f"{self.status}: {self.reason}"


def read_resolution(run_id: int, data: dict[str, Any]) -> Resolution:
    return Resolution(
        run_id=run_id,
        attempt=int(data["attempt"]),
        status=data["status"],
        fingerprint=str(data["fingerprint"]),
        block=str(data["block"]),
        reason=str(data["reason"]),
        changes=tuple(Change(**change) for change in data["changes"]),
        commit=data["commit"],
        ignored=tuple(data["ignored"]),
        detail=data.get("detail"),
    )


def run_resolutions(run_log: RunLog, run_id: int) -> list[Resolution]:
    """One run's, oldest first."""
    events = run_log.events_since(0, run_id=run_id, limit=ALL)
    return [read_resolution(run_id, e.payload) for e in events if e.kind is EventKind.RESOLUTION]


def resolutions_since_person(run_log: RunLog, run_id: int) -> list[Resolution]:
    """The run's since a person last unblocked the ticket or sent it back (here or on the
    pull request), oldest first: what is before that is about a settled block."""
    found: list[Resolution] = []
    for event in run_log.events_since(0, run_id=run_id, limit=ALL):
        if event.kind is EventKind.RESOLUTION:
            found.append(read_resolution(run_id, event.payload))
        elif event.kind is EventKind.LOG and (
            event.payload.get("message") in (UNBLOCKED_BY_USER, REJECTED_BY_USER)
            or "pr_review" in event.payload
        ):
            found = []
    return found


def ticket_resolutions(run_log: RunLog, ticket_id: str) -> list[Resolution]:
    """The ticket's over every run it ever had, oldest first."""
    runs = reversed(run_log.list_runs(ticket_id=ticket_id, limit=ALL))
    return [found for run in runs for found in run_resolutions(run_log, run.id)]


def resolver_changes(run_log: RunLog, ticket_id: str) -> str | None:
    """What the resolver changed on the ticket, in one line; None when untouched."""
    applied = [r for r in ticket_resolutions(run_log, ticket_id) if r.touched]
    what = dict.fromkeys(change.what for found in applied for change in found.changes)
    return f"SpoolHQ's resolver changed {', '.join(what)}" if what else None


def resolver_commits(run_log: RunLog, run_id: int) -> list[str]:
    """The run's resolver commits on the ticket's branch, oldest first."""
    return [r.commit for r in run_resolutions(run_log, run_id) if r.commit is not None]


def can_send_back(attempt: Attempt) -> bool:
    """Its agent worked, and the gates or a review say what is wrong with that work."""
    reviewed = (attempt.failure or {}).get("class") == "review"
    return attempt.agent_started and (
        attempt.status is AttemptStatus.GATES_FAILED
        or (attempt.status is AttemptStatus.CHANGES_REQUESTED and reviewed)
    )


def said(found: Resolution) -> str:
    """What it did, for the reason of the block that came after."""
    if found.status == "applied":
        return f"Earlier, SpoolHQ's resolver {found.summary} after this block: {found.block}"
    return f"SpoolHQ's resolver {found.summary}"


def listed(changes: Sequence[Change]) -> str:
    return "\n\n".join(
        f"{c.what}, before:\n{c.before}\n{c.what}, now:\n{c.after or '(withdrawn)'}"
        for c in changes
    )


def note_for(changes: Sequence[Change], *, together: bool) -> str:
    """What the next attempt's prompt says about the resolution. ``together``: only product
    problems and scope findings were open, so the note is about those."""
    if changes[0].what == SENT_BACK:
        return f"{FROM_RESOLVER} sent the work back and says what is left: {changes[0].after}"
    if changes[0].what == NOTE and together:
        return f"{FROM_RESOLVER} says how to solve the open problems together: {changes[0].after}"
    if changes[0].what == NOTE:
        return f"{FROM_RESOLVER} decided a gap the ticket left open: {changes[0].after}"
    return (
        f"{FROM_RESOLVER} changed this ticket's criteria. The ticket above already has the new "
        f"text; if your work already meets it, change nothing.\n\n{listed(changes)}"
    )


def describe_resolutions(found: Sequence[Resolution]) -> list[str]:
    """The lines ``spool runs show`` prints: the mark, then each time the resolver acted."""
    lines = [f"⚠ {TOUCHED}"] if any(r.touched for r in found) else []
    for r in found:
        commit = f" · commit {r.commit[:7]}" if r.commit else ""
        lines.append(f"  run {r.run_id}, after attempt {r.attempt}: {r.summary}{commit}")
        lines.append(f"    blocked on: {r.block}")
        if r.status == "applied":
            lines.append(f"    why: {r.reason}")
        for change in r.changes:
            lines.append(f"    {change.what}")
            for label, text in (("before", change.before), ("after", change.after)):
                shown = (text if text is not None else "(none)").replace("\n", "\n              ")
                lines.append(f"      {label + ':':<7} {shown}")
        lines += [f"    ignored: {line}" for line in r.ignored]
    return lines

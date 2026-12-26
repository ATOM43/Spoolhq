"""What happened to a ticket (T116), oldest first and over all its runs: every failed gate
run, rejection, block and who cleared it, what the resolver did, each rule skipped to merge.

Worked out from the run log's events, the attempts and their review files each time it is
read, never stored. Every text is untrusted (ticket, reviewer and agent text): shown plain.
"""

import json
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from spoolhq.services.runloop.artifacts import (
    GatesReport,
    ReviewReport,
    gates_report,
    review_report,
)
from spoolhq.services.runloop.resolutions import ALL, NOTE, Resolution, read_resolution
from spoolhq.services.runloop.setup import PLAN
from spoolhq.services.runloop.unverified import RULE as UNVERIFIED
from spoolhq.services.runloop.unverified import unverified_items
from spoolhq.services.runloop.withdrawals import one_line
from spoolhq.services.runs import (
    REJECTED_BY_USER,
    UNBLOCKED_BY_USER,
    WORK_KEPT,
    ArtifactName,
    Attempt,
    AttemptStatus,
    Event,
    EventKind,
    RunLog,
    RunStatus,
    attempt_files,
    dropped_refs,
    ticket_events,
)

HistoryKind = Literal[
    "gates_failed",
    "review_rejected",
    "blocked",
    "resolver",
    "unblocked",
    "approved",
    "rejected",
    "waived",
    "case_withdrawn",
    "paused",
    "merged",
    "cancelled",
    "discarded",
]
LABELS: dict[HistoryKind, str] = {
    "gates_failed": "Gates failed",
    "review_rejected": "Review rejected",
    "blocked": "Blocked",
    "resolver": "Resolver",
    "unblocked": "Unblocked by you",
    "approved": "Approved by you",
    "rejected": "Rejected by you",
    "waived": "Rule skipped",
    "case_withdrawn": "Case withdrawn",
    "paused": "Paused",
    "merged": "Merged",
    "cancelled": "Cancelled",
    "discarded": "Discarded by you",
}
SAID = (
    "blocked",
    "resolver",
    "unblocked",
    "approved",
    "rejected",
    "paused",
    "cancelled",
    "discarded",
)
"""Whose title doesn't say enough: the line in the CLI ends with the first text."""
MAX_ENTRIES = 100
BRANCH_NAME = "<name>"
"""The user picks the name of the branch they get kept work back on."""
TEXT_CHARS = 2_000
TITLE_CHARS = 200
UNREADABLE = "The attempt's report is missing or damaged."
NO_REASON = "No reason was recorded."
WAITING = RunStatus.AWAITING_APPROVAL
EVENTS = (
    EventKind.ATTEMPT_STARTED,
    EventKind.ATTEMPT_FINISHED,
    EventKind.RUN_STATUS,
    EventKind.RUN_PHASE,
    EventKind.RESOLUTION,
    EventKind.POLICY_DECISION,
    EventKind.ACCEPTANCE_WITHDRAWN,
    EventKind.LOG,
    EventKind.INTEGRATE,
)


@dataclass(frozen=True)
class HistoryText:
    label: str
    text: str


@dataclass(frozen=True)
class HistoryEntry:
    ts: str
    run_id: int
    attempt: int | None
    """The run's latest attempt at that time; None before its first."""
    kind: HistoryKind
    title: str
    """The entry in one line: ``Resolver · sent the implementer a note``."""
    texts: tuple[HistoryText, ...]


@dataclass(frozen=True)
class History:
    entries: tuple[HistoryEntry, ...] = ()
    """The newest ``MAX_ENTRIES``, oldest first."""
    hidden: int = 0
    """How many older ones were left out."""


Found = tuple[HistoryKind, str, Iterable[tuple[str, str | None]]]
"""An entry's kind, the rest of its title, and its texts by label."""


def _entry(event: Event, attempt: Attempt | None, found: Found) -> HistoryEntry:
    kind, detail, texts = found
    title = f"{LABELS[kind]} · {detail}" if detail else LABELS[kind]
    return HistoryEntry(
        ts=event.ts,
        run_id=event.run_id,
        attempt=attempt.number if attempt else None,
        kind=kind,
        title=one_line(title, TITLE_CHARS),
        texts=tuple(
            HistoryText(
                one_line(label, TITLE_CHARS),
                text if len(text) <= TEXT_CHARS else text[: TEXT_CHARS - 1] + "…",
            )
            for label, text in ((label, text or NO_REASON) for label, text in texts)
        ),
    )


# --- the attempts' files --------------------------------------------------------------


def _report(attempt: Attempt, name: ArtifactName) -> GatesReport | ReviewReport | None:
    """The attempt's gates or review report; None when it is missing or damaged."""
    read = gates_report if name is ArtifactName.GATES else review_report
    try:
        path = attempt_files(attempt.workspace, attempt)[name.value]
        return read(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _gates(attempt: Attempt, failed: Sequence[str]) -> Found:
    if not failed:  # from before T71, or gates that failed on the merged code
        report = _report(attempt, ArtifactName.GATES)
        results = report.results if isinstance(report, GatesReport) else []
        failed = [r.name for r in results if r.state in ("failed", "timed_out")]
    names = ", ".join(failed)
    return "gates_failed", names, [("Failed gates", names or UNREADABLE)]


def _review(attempt: Attempt) -> Found:
    report = _report(attempt, ArtifactName.REVIEW)
    if not isinstance(report, ReviewReport) or report.stopped:
        failed = (attempt.failure or {}).get("failed", [])
        return "review_rejected", ", ".join(failed), [("Review", UNREADABLE)]
    names, texts = [], []
    for number, item in enumerate(report.items, start=1):
        if item.result == "met":
            continue
        names.append(f"item {number}")
        said = [item.text, item.reason, item.downgraded]
        result = "not met" if item.result == "not_met" else "not checked"
        texts.append((f"Item {number}, {result}", "\n\n".join(filter(None, said))))
    for finding in report.scope_findings:
        names.append(f"scope {finding.file}")
        texts.append((f"Outside the scope: {finding.file}", finding.reason))
    for p in report.product_problems or []:
        if p.sent_back:
            names.append(f"{p.kind} {p.file}")
            places = f"{p.file} · {p.location}\n{p.against.file} · {p.against.location}"
            when = f"When: {p.when}\n\n" if p.when else ""
            said_so = f"{p.problem}\n\n{places}\n\n{when}Fix: {p.fix}"
            texts.append((f"Problem with the rest of the product, {p.kind}", said_so))
    return "review_rejected", ", ".join(names), texts


# --- the events -----------------------------------------------------------------------


def _resolver(found: Resolution) -> Found:
    texts: list[tuple[str, str | None]] = [("Why", found.reason)]
    did: str = found.status
    if found.sent_back:
        did = found.summary
        texts.append(("What is left", found.changes[0].after))
    elif found.status == "applied" and found.changes[0].what == NOTE:
        did = "sent the implementer a note"
        texts.append(("Note to the implementer", found.changes[0].after))
    elif found.status == "applied":
        did = "changed " + ", ".join(change.what for change in found.changes)
        for change in found.changes:
            texts.append((f"{change.what}, before", change.before or "(none)"))
            texts.append((f"{change.what}, after", change.after or "(withdrawn)"))
    if found.commit:
        texts.append(("Commit", found.commit))
    texts += [("Ignored in its answer", line) for line in found.ignored]
    return "resolver", did, texts


def _waived(payload: dict[str, Any], attempt: Attempt | None) -> list[Found]:
    """The rules a merge-policy decision skipped. ``unverified_items`` counts when a person
    still has to decide, too: the setting already let those items past the review."""
    allow = "run.unattended_allow: "
    known = {"unattended": "run.unattended", PLAN: "the approved plan"}
    skipped = [
        (hit, known.get(hit["by"], allow + hit["rule"])) for hit in payload.get("waived", [])
    ]
    skipped += [
        (hit, f"{allow}{UNVERIFIED}, at the review; a person decides the merge")
        for hit in payload.get("rules", [])
        if hit["rule"] == UNVERIFIED
    ]
    entries: list[Found] = []
    for hit, setting in skipped:
        texts = [("Detail", hit["detail"]), ("Allowed by", setting)]
        if hit["rule"] == UNVERIFIED:
            items = unverified_items([attempt] if attempt else [])
            texts += [(f"Item {i.index}, not verified", f"{i.item}\n\n{i.reason}") for i in items]
            texts += [] if items else [("Items", UNREADABLE)]
        entries.append(("waived", hit["rule"], texts))
    return entries


def _kept(data: dict[str, Any], dropped: Collection[str]) -> Found:
    """A cancelled or discarded ticket's finished attempts, and how to get them back."""
    commits = "1 commit" if data["commits"] == 1 else f"{data['commits']} commits"
    if data["ref"] in dropped:
        return data["how"], f"{commits}, no longer kept", []
    back = f"git switch -c {BRANCH_NAME} {data['ref']}"
    return data["how"], f"{commits} kept", [("To get them back", back)]


def _found(
    event: Event, attempt: Attempt | None, ticket_id: str, dropped: Collection[str]
) -> list[Found]:
    """What ``event`` adds to the history; most add nothing."""
    data, kind = event.payload, event.kind
    if kind is EventKind.ATTEMPT_FINISHED and attempt is not None:
        failure = attempt.failure or {}
        if data["status"] == AttemptStatus.GATES_FAILED:
            return [_gates(attempt, failure.get("failed", []))]
        # A reviewer that stopped early rejected nothing, though the attempt says so.
        rejected = data["status"] == AttemptStatus.CHANGES_REQUESTED
        return [_review(attempt)] if rejected and failure.get("class", "review") == "review" else []
    if kind is EventKind.RUN_PHASE:
        text = str(data.get("text", ""))
        blocked = f"{ticket_id} · blocked · "  # the resolver acts before the run says so
        if data.get("phase") == "resolver" and text.startswith(blocked):
            return [("blocked", "", [("Reason", text.removeprefix(blocked))])]
        if text == f"{ticket_id} · integrate · gates_failed" and attempt is not None:
            return [_gates(attempt, [])]
    if kind is EventKind.RUN_STATUS and data["to"] == RunStatus.BLOCKED:
        return [("blocked", "", [("Reason", data["reason"])])]
    if kind is EventKind.RUN_STATUS and data["to"] == RunStatus.PAUSED:
        return [("paused", "", [("Reason", data["reason"])])]
    if kind is EventKind.RESOLUTION:
        return [_resolver(read_resolution(event.run_id, data))]
    if kind is EventKind.LOG and data.get("message") == UNBLOCKED_BY_USER:
        return [("unblocked", "", [("Your note", data.get("user_note"))])]
    if kind is EventKind.LOG and data.get("message") == REJECTED_BY_USER:
        return [("rejected", "", [("Your note", data.get("user_note"))])]
    if kind is EventKind.LOG and data.get("message") == WORK_KEPT:
        return [_kept(data, dropped)]
    if kind is EventKind.POLICY_DECISION:
        return _waived(data, attempt)
    if kind is EventKind.ACCEPTANCE_WITHDRAWN:
        texts = [("Case", data["case"]), ("Reason", data["reason"])]
        return [("case_withdrawn", f"item {data['item']}", texts)]
    if kind is EventKind.INTEGRATE:
        return [("merged", data["commit"][:7], [("Commit", data["commit"])])]
    return []


def _sent_back(log: dict[str, Any]) -> bool:
    """You rejected the waiting ticket, or a review on GitHub requested changes."""
    return log.get("message") == REJECTED_BY_USER or "pr_review" in log


def ticket_history(run_log: RunLog, ticket_id: str) -> History:
    runs = run_log.list_runs(ticket_id=ticket_id, limit=ALL)
    attempts = {a.id: a for run in runs for a in run_log.list_attempts(run.id)}
    current: dict[int, Attempt] = {}
    entries: list[HistoryEntry] = []
    unresolved: str | None = None
    """The block the resolver just left as it was, which the run is about to end on."""
    waiting: str | None = None
    """Why the ticket waits for a person, until one approves it or sends it back."""
    events = ticket_events(run_log, ticket_id, EVENTS)
    dropped = dropped_refs(events)
    for event in events:
        if event.attempt_id in attempts:
            current[event.run_id] = attempts[event.attempt_id]
        attempt = current.get(event.run_id)
        if event.kind is EventKind.ATTEMPT_STARTED:
            unresolved = None
        elif event.kind is EventKind.RESOLUTION:
            applied = event.payload["status"] == "applied"
            unresolved = None if applied else event.payload["block"]
        elif event.kind is EventKind.RUN_STATUS and event.payload["to"] == RunStatus.BLOCKED:
            if unresolved is not None and str(event.payload["reason"]).startswith(unresolved):
                continue
        elif event.kind is EventKind.RUN_STATUS and event.payload["to"] == WAITING:
            reason = event.payload["reason"] or NO_REASON
            waiting = reason.split("; approve with `spool")[0]  # not how to approve it
        elif event.kind is EventKind.RUN_STATUS and event.payload["from"] == WAITING:
            # Not every approval leaves an event of its own; it runs on, or (held by the
            # authoring pass) ends to start over. A merged or closed pull request does neither.
            if waiting and event.payload["to"] in (RunStatus.RUNNING, RunStatus.CANCELLED):
                approved: Found = ("approved", "", [("It waited because", waiting)])
                entries.append(_entry(event, attempt, approved))
            waiting = None
        elif event.kind is EventKind.LOG and _sent_back(event.payload):
            waiting = None
        elif event.kind is EventKind.POLICY_DECISION:  # asked again: only the last one counts
            entries = [e for e in entries if (e.run_id, e.kind) != (event.run_id, "waived")]
        entries += [
            _entry(event, attempt, found) for found in _found(event, attempt, ticket_id, dropped)
        ]
    return History(tuple(entries[-MAX_ENTRIES:]), max(len(entries) - MAX_ENTRIES, 0))


def describe_history(history: History) -> list[str]:
    """The lines ``spool tickets show`` prints: one per entry, with its reason or note."""
    lines = [f"  ({history.hidden} older entries hidden)"] if history.hidden else []
    for e in history.entries:
        where = f"run {e.run_id}" + (f" #{e.attempt}" if e.attempt is not None else "")
        said = f": {one_line(e.texts[0].text, TITLE_CHARS)}" if e.kind in SAID and e.texts else ""
        lines.append(f"  {e.ts}  {where}  {e.title}{said}")
    return ["History:", *lines] if lines else []

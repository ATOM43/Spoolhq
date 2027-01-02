"""Unattended ``run all``: which endings it carries on past, its spend ceilings, and the
end-of-run summary. The waived merge-policy rules are ``policy.waive``. See
``docs/run-loop.md#unattended-mode``.
"""

import json
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from spoolhq.services.projects import Project
from spoolhq.services.runloop.failures import overload_paused
from spoolhq.services.runloop.model import Ending, EndKind, RunContext, RunPlace
from spoolhq.services.runloop.product import follow_ups
from spoolhq.services.runloop.resolutions import run_resolutions
from spoolhq.services.runloop.unverified import unverified_items
from spoolhq.services.runloop.withdrawals import LISTED, run_withdrawn
from spoolhq.services.runs import (
    MAX_PAYLOAD_BYTES,
    Attempt,
    EventKind,
    Run,
    RunLog,
    RunStatus,
    load_session,
    save_session,
)
from spoolhq.services.scheduler.graph import sort_tickets
from spoolhq.services.tickets import list_tickets

CARRIES_ON = (EndKind.DONE, EndKind.HELD, EndKind.BLOCKED)


HOLD_WARNING = (
    "run.integration is hold: every ticket waits for a person, so this unattended run "
    "merges nothing"
)
SHORT_REASONS = (200, 60)
"""What the summary's reasons are cut to, in turn, when it doesn't fit into an event."""
RESUMABLE = (RunStatus.PAUSED, RunStatus.INTERRUPTED)


@dataclass
class Session:
    """One unattended ``run all``, stored on the run it is working on (``runs.unattended``)
    so that its totals and its plan-wide continuation survive pauses and restarts."""

    budget_tokens: int | None
    budget_minutes: int | None
    runs: dict[int, int] = field(default_factory=dict)
    """Each run worked on, with its weighted tokens when the session first counted it."""
    worked_s: float = 0.0
    """Working time across every resume; paused time is not counted."""
    since: float | None = None
    hit: str | None = None
    """The ceiling that paused the run: ``budget_tokens`` or ``budget_minutes``."""

    not_started: tuple[str, str] | None = None
    """The ticket ``run all`` stopped before because a role can't run, and why (T79)."""

    @classmethod
    def for_run(cls, project: Project, mode: str) -> "Session | None":
        run = project.run
        unattended = run.unattended and mode in ("all", "queue")
        return cls(run.budget_tokens, run.budget_minutes) if unattended else None

    @classmethod
    def load(cls, project: Project, run_log: RunLog, run: Run) -> "Session | None":
        """The session a paused or interrupted ``run`` carries, while unattended is on."""
        data = load_session(run_log, run.id) if run.status in RESUMABLE else None
        if data is None or not project.run.unattended:
            return None
        runs = {int(run_id): at for run_id, at in data["runs"].items()}
        return cls(data["budget_tokens"], data["budget_minutes"], runs, data["worked_s"])

    def save(self, run_log: RunLog, run_id: int) -> None:
        data = {
            "budget_tokens": self.budget_tokens,
            "budget_minutes": self.budget_minutes,
            "runs": {str(run): at for run, at in self.runs.items()},
            "worked_s": self.minutes() * 60,
        }
        save_session(run_log, run_id, data)

    def begin(self, ctx: RunPlace) -> None:
        """The worker starts, or a person resumed: the ceilings are read again, so raising
        one lets a paused run go on; the totals carry on."""
        run = ctx.project.run
        if not self.runs and run.integration == "hold":
            ctx.phase("unattended", HOLD_WARNING)
        self.budget_tokens, self.budget_minutes, self.hit = (
            run.budget_tokens,
            run.budget_minutes,
            None,
        )
        self.since = time.monotonic()

    def watch(self, ctx: RunContext) -> Callable[[], str | None]:
        """Count ``ctx``'s run from now; the check ``drive`` makes between steps, which
        also stores the session, so a crash loses at most one step's working time."""
        self.runs.setdefault(ctx.run.id, ctx.run_log.run_usage(ctx.run.id).weighted_tokens)
        self.save(ctx.run_log, ctx.run.id)

        def check() -> str | None:
            reason = self.ceiling(ctx.run_log)
            self.save(ctx.run_log, ctx.run.id)
            return reason

        return check

    def spent(self, run_log: RunLog) -> int:
        return sum(run_log.run_usage(run).weighted_tokens - at for run, at in self.runs.items())

    def minutes(self) -> float:
        running = time.monotonic() - self.since if self.since is not None else 0.0
        return (self.worked_s + running) / 60

    def ceiling(self, run_log: RunLog) -> str | None:
        """Why the run pauses now, or None. Both totals count every resume."""
        spent, minutes = self.spent(run_log), self.minutes()
        if self.budget_tokens is not None and spent >= self.budget_tokens:
            self.hit = "budget_tokens"
            used = f"{spent:,} of {self.budget_tokens:,} weighted tokens"
        elif self.budget_minutes is not None and minutes >= self.budget_minutes:
            self.hit = "budget_minutes"
            used = f"{minutes:.0f} of {self.budget_minutes} minutes"
        else:
            return None
        return f"run.{self.hit} reached ({used} in total); raise it and resume to continue"

    def finish(self, ctx: RunPlace, ending: Ending) -> None:
        """The worker stops: store the totals; record the summary unless the daemon is
        shutting down (the run is then resumed as unattended after the restart)."""
        if self.since is not None:
            self.worked_s += time.monotonic() - self.since
            self.since = None
        self.save(ctx.run_log, ctx.run.id)
        if ending.kind is not EndKind.STOPPED:
            record_summary(ctx, self)


def carries_on(ending: Ending, session: Session | None) -> bool:
    """Whether ``run all`` picks the next ready ticket after ``ending``."""
    return ending.kind is EndKind.DONE or (session is not None and ending.kind in CARRIES_ON)


def _merged_unasked(project: str, run: Run | None, attempts: Sequence[Attempt]) -> str:
    """What the resolver changed on a ticket ``run.unattended_allow`` let merge anyway, and
    which items nobody verified, with where to read more; empty for any other. Named, not
    quoted: an event holds 128 KiB."""
    if run is None:
        return ""
    show, said = f"spool runs show {project} {run.id}", []
    for hit in (run.policy or {}).get("waived", []):
        if hit["rule"] == "resolver_touched":
            said.append(f"merged without asking: {hit['detail']} (both texts: `{show}`)")
    if found := unverified_items(attempts):
        numbers = ", ".join(str(u.index) for u in found)
        said.append(f"merged with unverified items: {numbers} (see {show})")
    return "; ".join(said)


def summary(ctx: RunPlace, session: Session) -> dict[str, Any]:
    """Every ticket in the plan once with the status it is in, never translated, the
    reason (for a merged one, what the block resolver changed on it if nobody was asked),
    and the attempts and weighted tokens of its latest run; then the ceilings,
    whether ``run.integration: hold`` kept every ticket for a person, and how many follow-ups
    the tickets this session worked on left. ``withdrawn``, only
    when there are any, lists the acceptance cases withdrawn in those latest runs (T94)."""
    log = ctx.run_log
    tickets = sort_tickets(list_tickets(ctx.project.name, projects_dir=ctx.projects_dir).tickets)
    statuses = {ticket.id: ticket.meta.status for ticket in tickets}
    rows, withdrawn = [], []
    for ticket in tickets:
        runs = log.list_runs(ticket_id=ticket.id, limit=1)
        latest, status = (runs[0] if runs else None), ticket.meta.status
        attempts = log.list_attempts(latest.id) if latest is not None else []
        reason = (latest.reason if latest is not None else None) or ""
        unmet = [d for d in ticket.meta.depends_on if statuses.get(d) != "done"]
        if status == "done":
            reason = _merged_unasked(ctx.project.name, latest, attempts)
        elif status == "awaiting_approval":
            reason = f"waits for a person: {reason}" if reason else "waits for a person"
        elif status == "blocked":
            reason = reason or "blocked"
        elif status == "running" and latest is not None:
            reason = f"run {latest.status.value}" + (f": {reason}" if reason else "")
        elif unmet:
            reason = "not reached: waits on " + ", ".join(
                f"{d} ({statuses.get(d, 'missing')})" for d in unmet
            )
        elif session.not_started is not None and session.not_started[0] == ticket.id:
            reason = f"not reached: {session.not_started[1]}"
        else:
            reason = "not reached"
        # A block's own reason already says what the resolver did.
        if latest is not None and status in ("done", "awaiting_approval", "running"):
            if any(found.sent_back for found in run_resolutions(log, latest.id)):
                reason = "; ".join(filter(None, [reason, "Resolver · sent the work back"]))
        overloads = sum(overload_paused(a) for a in attempts)
        rows.append(
            {
                "ticket_id": ticket.id,
                "status": status,
                "reason": reason,
                "attempts": len(attempts) - overloads,
                "overload_pauses": overloads,
                "tokens": log.run_usage(latest.id).weighted_tokens if latest is not None else 0,
            }
        )
        if latest is not None:
            found = run_withdrawn(log, latest.id)
            withdrawn += [{"ticket_id": ticket.id, **w.brief()} for w in found]
    ceilings = {
        "budget_tokens": session.budget_tokens,
        "budget_minutes": session.budget_minutes,
        "spent_tokens": session.spent(log),
        "worked_minutes": round(session.minutes(), 1),
        "hit": session.hit,
    }
    worked_on = {log.get_run(run).ticket_id for run in session.runs}
    data = {
        "tickets": rows,
        "ceilings": ceilings,
        "hold": ctx.project.run.integration == "hold",
        "follow_ups": sum(found.ticket_id in worked_on for found in follow_ups(log)),
    }
    return {**data, "withdrawn": withdrawn} if withdrawn else data


def _payload(ctx: RunPlace, data: dict[str, Any]) -> dict[str, Any]:
    """The summary's event, its text made from ``data``."""
    lines = ["unattended run summary:"]
    for row in data["tickets"]:
        why = f" · {row['reason']}" if row["reason"] else ""
        usage = f"{row['attempts']} attempts · {row['tokens']:,} tokens"
        if row["overload_pauses"]:
            usage += f" · paused {row['overload_pauses']}× for a provider overload"
        lines.append(f"  {row['ticket_id']} {row['status']} · {usage}{why}")
    if more := data.get("tickets_more"):
        lines.append(f"  and {more} more; see spool tickets list {ctx.project.name}")
    if count := data.get("done_more"):
        lines.append(f"  {count} done")
    c = data["ceilings"]
    lines.append(
        f"  ceilings: budget_tokens {c['budget_tokens'] or 'unset'} ({c['spent_tokens']:,} spent),"
        f" budget_minutes {c['budget_minutes'] or 'unset'} ({c['worked_minutes']} worked);"
        f" hit: {c['hit'] or 'none'}"
    )
    if data["hold"]:
        lines.append(f"  {HOLD_WARNING}")
    if count := data["follow_ups"]:
        lines.append(f"  follow-ups: {count} (see spool run follow-ups {ctx.project.name})")
    if "withdrawn" in data:
        lines.append("Decided while you were away:")
        lines += [
            f'  {w["ticket_id"]} · withdrew case "{w["case"]}" (item {w["item"]}): {w["reason"]}'
            for w in data["withdrawn"]
        ]
        if more := data.get("withdrawn_more"):
            lines.append(f"  and {more} more; see spool runs show")
    return {"phase": "summary", "text": "\n".join(lines), "summary": data}


def _shorter(data: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """``data`` in ever shorter forms: the reasons cut, fewer withdrawn cases, the done tickets
    counted, then ever fewer of the others, from the end."""
    withdrawn = data.pop("withdrawn", [])

    def cases(listed: int) -> dict[str, Any]:
        more = len(withdrawn) - listed
        shown = {"withdrawn": withdrawn[:listed]} if withdrawn else {}
        return {**data, **shown, **({"withdrawn_more": more} if more > 0 else {})}

    yield cases(LISTED)
    for most in SHORT_REASONS:
        rows = [{**row, "reason": _cut(row["reason"], most)} for row in data["tickets"]]
        data["tickets"] = rows
        yield cases(LISTED)
    for listed in range(LISTED - 1, -1, -1):
        yield cases(listed)
    left = [row for row in data["tickets"] if row["status"] != "done"]
    if done := len(data["tickets"]) - len(left):
        data["done_more"] = done
    for listed in range(len(left), -1, -1):
        data["tickets"] = left[:listed]
        if listed < len(left):
            data["tickets_more"] = len(left) - listed
        yield cases(0)


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else text[: most - 1] + "…"


def record_summary(ctx: RunPlace, session: Session) -> None:
    """The summary as the run's last phase event, which ``spool run all`` prints: the longest
    of its forms (``_shorter``) that an event holds."""
    for data in _shorter(summary(ctx, session)):
        payload = _payload(ctx, data)
        if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) <= MAX_PAYLOAD_BYTES:
            break
    ctx.run_log.append_event(ctx.run.id, EventKind.RUN_PHASE, payload)

"""Unattended ``run all``: which endings it carries on past, its spend ceilings, and the
end-of-run summary. The waived merge-policy rules are ``policy.waive``. See
``docs/run-loop.md#unattended-mode``.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from spoolhq.services.projects import Project
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runs import EventKind, RunLog
from spoolhq.services.scheduler.graph import sort_tickets
from spoolhq.services.tickets import list_tickets

CARRIES_ON = (EndKind.DONE, EndKind.HELD, EndKind.BLOCKED)


@dataclass
class Session:
    """One unattended ``run all``, kept across its pauses while the daemon runs."""

    budget_tokens: int | None
    budget_minutes: int | None
    runs: dict[int, int] = field(default_factory=dict)
    """Each run worked on, with its weighted tokens when the budget window opened."""
    worked_s: float = 0.0
    since: float | None = None
    hit: str | None = None
    """The ceiling that paused the run: ``budget_tokens`` or ``budget_minutes``."""

    @classmethod
    def for_run(cls, project: Project, mode: str) -> "Session | None":
        run = project.run
        unattended = run.unattended and mode == "all"
        return cls(run.budget_tokens, run.budget_minutes) if unattended else None

    def begin(self, run_log: RunLog) -> None:
        """The worker starts; after a ceiling paused it, a person resumed: a new window."""
        if self.hit is not None:
            self.hit, self.worked_s = None, 0.0
            self.runs = {run: run_log.run_usage(run).weighted_tokens for run in self.runs}
        self.since = time.monotonic()

    def watch(self, ctx: RunContext) -> Callable[[], str | None]:
        """Count ``ctx``'s run from now; the check ``drive`` makes between steps."""
        self.runs.setdefault(ctx.run.id, ctx.run_log.run_usage(ctx.run.id).weighted_tokens)
        return lambda: self.ceiling(ctx.run_log)

    def spent(self, run_log: RunLog) -> int:
        return sum(run_log.run_usage(run).weighted_tokens - at for run, at in self.runs.items())

    def minutes(self) -> float:
        running = time.monotonic() - self.since if self.since is not None else 0.0
        return (self.worked_s + running) / 60

    def ceiling(self, run_log: RunLog) -> str | None:
        """Why the run pauses now, or None."""
        spent, minutes = self.spent(run_log), self.minutes()
        if self.budget_tokens is not None and spent >= self.budget_tokens:
            self.hit = "budget_tokens"
            used = f"{spent:,} of {self.budget_tokens:,} weighted tokens"
        elif self.budget_minutes is not None and minutes >= self.budget_minutes:
            self.hit = "budget_minutes"
            used = f"{minutes:.0f} of {self.budget_minutes} minutes"
        else:
            return None
        return f"run.{self.hit} reached ({used}); resume to continue with a new budget"

    def finish(self, ctx: RunContext, ending: Ending) -> None:
        """The worker stops: record the summary, unless the daemon is shutting down."""
        if self.since is not None:
            self.worked_s += time.monotonic() - self.since
            self.since = None
        if ending.kind is not EndKind.STOPPED:
            record_summary(ctx, self)


def carries_on(ending: Ending, session: Session | None) -> bool:
    """Whether ``run all`` picks the next ready ticket after ``ending``."""
    return ending.kind is EndKind.DONE or (session is not None and ending.kind in CARRIES_ON)


def summary(ctx: RunContext, session: Session) -> dict[str, Any]:
    """Every ticket in the plan once, as merged, blocked or not reached, with the reason,
    attempts and weighted tokens of its latest run; then the ceilings."""
    log = ctx.run_log
    tickets = sort_tickets(list_tickets(ctx.project.name, projects_dir=ctx.projects_dir).tickets)
    statuses = {ticket.id: ticket.meta.status for ticket in tickets}
    rows = []
    for ticket in tickets:
        runs = log.list_runs(ticket_id=ticket.id, limit=1)
        latest, status = (runs[0] if runs else None), ticket.meta.status
        reason = (latest.reason if latest is not None else None) or ""
        unmet = [d for d in ticket.meta.depends_on if statuses.get(d) != "done"]
        if status == "done":
            outcome, reason = "merged", ""
        elif status in ("blocked", "awaiting_approval"):
            outcome, reason = "blocked", reason or status
        elif status == "running":
            outcome, reason = "not_reached", f"paused: {reason}" if reason else "paused"
        elif unmet:
            outcome = "not_reached"
            reason = "waits on " + ", ".join(f"{d} ({statuses.get(d, 'missing')})" for d in unmet)
        else:
            outcome, reason = "not_reached", status
        rows.append(
            {
                "ticket_id": ticket.id,
                "outcome": outcome,
                "reason": reason,
                "attempts": len(log.list_attempts(latest.id)) if latest is not None else 0,
                "tokens": log.run_usage(latest.id).weighted_tokens if latest is not None else 0,
            }
        )
    ceilings = {
        "budget_tokens": session.budget_tokens,
        "budget_minutes": session.budget_minutes,
        "spent_tokens": session.spent(log),
        "worked_minutes": round(session.minutes(), 1),
        "hit": session.hit,
    }
    return {"tickets": rows, "ceilings": ceilings}


def record_summary(ctx: RunContext, session: Session) -> None:
    """The summary as the run's last phase event, which ``spool run all`` prints."""
    data = summary(ctx, session)
    lines = ["unattended run summary:"]
    for row in data["tickets"]:
        why = f" · {row['reason']}" if row["reason"] else ""
        usage = f"{row['attempts']} attempts · {row['tokens']:,} tokens"
        lines.append(f"  {row['ticket_id']} {row['outcome']} · {usage}{why}")
    c = data["ceilings"]
    lines.append(
        f"  ceilings: budget_tokens {c['budget_tokens'] or 'unset'} ({c['spent_tokens']:,} spent),"
        f" budget_minutes {c['budget_minutes'] or 'unset'} ({c['worked_minutes']} worked);"
        f" hit: {c['hit'] or 'none'}"
    )
    payload = {"phase": "summary", "text": "\n".join(lines), "summary": data}
    ctx.run_log.append_event(ctx.run.id, EventKind.RUN_PHASE, payload)

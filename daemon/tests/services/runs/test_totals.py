"""services/runs/totals.py: a workspace's usage, latest activity and a run's step."""

from pathlib import Path
from typing import Any

from spoolhq.services.runs import (
    UNBLOCKED_BY_USER,
    AttemptKind,
    AttemptStatus,
    EventKind,
    RunLog,
    RunStatus,
    latest_phase,
    project_totals,
    record_failure,
    record_policy,
    ticket_activity,
)


def test_an_empty_log_has_no_usage_and_no_activity(tmp_path: Path) -> None:
    with RunLog(tmp_path, daemon_instance="A") as log:
        totals = project_totals(log)
    assert (totals.tokens, totals.cost_micro_usd, totals.last_activity) == (0, None, None)


def test_usage_sums_tokens_and_cost_across_runs(tmp_path: Path) -> None:
    with RunLog(tmp_path, daemon_instance="A") as log:
        first = log.start_attempt(log.start_run("T01").id, AttemptKind.INITIAL)
        log.record_usage(first.id, 100, 50)  # a subscription: tokens, no cost
        second = log.start_attempt(log.start_run("T02").id, AttemptKind.INITIAL)
        log.record_usage(second.id, 1000, 500, 840_000)  # an API key: priced
        third = log.start_attempt(log.start_run("T03").id, AttemptKind.INITIAL)
        log.record_usage(third.id, 30, 20)
        totals = project_totals(log)
    assert totals.tokens == 200  # priced attempts count as dollars, not twice
    assert totals.cost_micro_usd == 840_000


def test_last_activity_is_the_latest_event_and_the_step_its_phase(tmp_path: Path) -> None:
    with RunLog(tmp_path, daemon_instance="A") as log:
        run = log.start_run("T01")
        assert latest_phase(log, run.id) is None
        log.append_event(run.id, EventKind.RUN_PHASE, {"phase": "implement", "text": "x"})
        log.append_event(run.id, EventKind.RUN_PHASE, {"phase": "gates", "text": "y"})
        latest = log.events_since(0)[-1]
        assert project_totals(log).last_activity == latest.ts
        assert latest_phase(log, run.id) == "gates"


WAIVED = {"mode": "direct", "rules": [], "waived": [{"rule": "unverified_items", "detail": "2"}]}


def ran(
    log: RunLog,
    ticket: str,
    *events: tuple[EventKind, dict[str, Any]],
    rejected: str | None = None,
    done: bool = True,
    policy: dict[str, Any] | None = None,
) -> None:
    """One run of ``ticket``: maybe an attempt ``rejected`` with that failure class, ``events``,
    an approved attempt, then ``done`` or blocked."""
    run = log.start_run(ticket)
    if rejected is not None:
        first = log.start_attempt(run.id, AttemptKind.INITIAL)
        record_failure(log, first, {"class": rejected, "failed": [], "fingerprint": rejected})
        log.finish_attempt(first.id, AttemptStatus.CHANGES_REQUESTED)
    for kind, payload in events:
        log.append_event(run.id, kind, payload)
    last = log.start_attempt(run.id, AttemptKind.REVIEW_RETRY)
    log.finish_attempt(last.id, AttemptStatus.APPROVED)
    if policy is not None:
        record_policy(log, run.id, policy)
    log.set_run_status(run.id, RunStatus.DONE if done else RunStatus.BLOCKED)


def resolved(status: str) -> tuple[EventKind, dict[str, Any]]:
    return EventKind.RESOLUTION, {"status": status}


BY_USER = (EventKind.LOG, {"message": UNBLOCKED_BY_USER, "user_note": "go"})


def test_marks_say_who_stepped_in_in_order(tmp_path: Path) -> None:
    with RunLog(tmp_path, daemon_instance="A") as log:
        ran(log, "T01", resolved("applied"))
        ran(log, "T02", policy=WAIVED)
        ran(log, "T03", BY_USER)
        ran(log, "T04", rejected="review")
        ran(log, "T05", BY_USER, resolved("applied"), rejected="review", policy=WAIVED)
        ran(log, "T06")
        ran(log, "T07", resolved("declined"), resolved("failed"), resolved("refused"))
        ran(log, "T08", resolved("applied"), rejected="review", done=False, policy=WAIVED)
        # A run that didn't merge: only who stepped in still counts after it.
        ran(log, "T09", BY_USER, rejected="review", done=False)
        ran(log, "T09")
        ran(log, "T10", rejected="agent_error")  # the reviewer stopped, and rejected nothing
        ran(log, "T11", (EventKind.LOG, {"message": "rejected by the user", "user_note": "x"}))
        found = {ticket: activity.marks for ticket, activity in ticket_activity(log).items()}
    assert found == {
        "T01": ("resolver",),
        "T02": ("unverified",),
        "T03": ("unblocked",),
        "T04": ("review_fixed",),
        "T05": ("resolver", "unverified", "unblocked", "review_fixed"),
        "T06": (),
        "T07": (),
        "T08": ("resolver",),
        "T09": ("unblocked",),
        "T10": (),
        "T11": (),
    }


def test_the_marks_of_200_tickets_take_as_many_queries_as_of_one(tmp_path: Path) -> None:
    def queries(log: RunLog) -> int:
        seen: list[str] = []
        with log._reading() as conn:
            conn.set_trace_callback(seen.append)
        ticket_activity(log)
        with log._reading() as conn:
            conn.set_trace_callback(None)
        return sum(statement.lstrip().startswith("SELECT") for statement in seen)

    with RunLog(tmp_path, daemon_instance="A") as log:
        ran(log, "T01", BY_USER, rejected="review")
        one = queries(log)
        for number in range(2, 201):
            ran(log, f"T{number:02d}", BY_USER, rejected="review")
        assert len(ticket_activity(log)) == 200
        assert queries(log) == one > 0

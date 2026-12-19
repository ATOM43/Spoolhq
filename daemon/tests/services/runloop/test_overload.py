"""A provider overload (T91): the run pauses, resumes by itself after a backing-off wait,
never spends an attempt or enters the no-progress check, and after
``limits.max_overload_resumes`` waits for a person instead of blocking."""

from datetime import timedelta
from pathlib import Path

import pytest

from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import Delivery, RunLoop
from spoolhq.services.runs import EventKind, RunLog, RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket
from tests.services.runloop.conftest import (
    PASSING,
    LoopFactory,
    ManualClock,
    Transcripts,
    failing,
)

REASON = "the implementer's provider is overloaded"


def limits(projects_dir: Path, **values: int) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    for key, value in values.items():
        setattr(settings.limits, key, value)
    save_project(settings, projects_dir=projects_dir)


def status(projects_dir: Path) -> str:
    return load_ticket("demo", "T01", projects_dir=projects_dir).meta.status


def fire(loop: RunLoop, clock: ManualClock, wait: timedelta) -> None:
    """Advance the clock past ``wait`` and the timer's 60 s, and let the resume run."""
    clock.advance(wait + timedelta(seconds=61))
    assert loop.timer.check() == ["demo"]
    loop.wait("demo")


def test_overloads_spend_no_retry_and_two_in_a_row_do_not_stop_the_ticket(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    worktrees: Path,
    clock: ManualClock,
) -> None:
    limits(projects_dir, gate_retries=1)
    loop, _ = make_loop(
        [
            transcripts.implement(),
            transcripts.implement(outcome="overloaded"),
            transcripts.implement(outcome="overloaded"),
            transcripts.implement(),
        ],
        [transcripts.review("approve")],
        gates=[failing("tests/t.py::test_a"), PASSING],
    )

    run = loop.start("demo")
    loop.wait("demo")
    log = registry.get("demo").run_log
    paused = log.get_run(run.id)
    assert (paused.status, paused.reason) == (
        RunStatus.PAUSED,
        f"{REASON}; automatic resume 1 of 3",
    )
    assert paused.reset_at == "2026-10-18T09:05:00.000Z"
    assert status(projects_dir) == "running"  # paused, not blocked
    assert (worktrees / "demo" / "T01").is_dir()
    assert loop.current("demo").attempts == 1  # the cut-off attempt is not counted

    fire(loop, clock, timedelta(minutes=5))
    fire(loop, clock, timedelta(minutes=15))

    assert log.get_run(run.id).status is RunStatus.DONE
    attempts = log.list_attempts(run.id)
    # One gate retry allowed, and the retry still passes after two overloads.
    assert [(a.kind.value, a.status.value) for a in attempts] == [
        ("initial", "gates_failed"),
        ("gate_retry", "interrupted"),
        ("gate_retry", "interrupted"),
        ("gate_retry", "approved"),
    ]
    assert [(a.failure or {}).get("class") for a in attempts[1:3]] == ["provider_overloaded"] * 2
    assert all("stop" not in (a.failure or {}) for a in attempts)


def test_resumes_back_off_then_the_run_waits_for_a_person_and_never_blocks(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    clock: ManualClock,
) -> None:
    loop, _ = make_loop(
        [*(transcripts.implement(outcome="overloaded") for _ in range(4)), transcripts.implement()],
        [transcripts.review("approve")],
    )
    run = loop.start("demo")
    loop.wait("demo")
    log = registry.get("demo").run_log

    resets = [log.get_run(run.id).reset_at]
    for wait in (5, 15, 45):
        fire(loop, clock, timedelta(minutes=wait))
        resets.append(log.get_run(run.id).reset_at)
    # Waits of 5, 15 and 45 minutes, each from when the previous resume started.
    assert resets == [
        "2026-10-18T09:05:00.000Z",
        "2026-10-18T09:21:01.000Z",
        "2026-10-18T10:07:02.000Z",
        None,
    ]
    waiting = log.get_run(run.id)
    assert waiting.status is RunStatus.PAUSED
    assert waiting.reason == (
        f"{REASON} after 3 automatic resumes (limits.max_overload_resumes); "
        "resume the run to try again, or cancel it"
    )
    assert loop.timer.due_at("demo") is None
    assert status(projects_dir) == "running"

    loop.resume("demo")  # a person tries again
    loop.wait("demo")
    assert log.get_run(run.id).status is RunStatus.DONE
    assert loop.current("demo").attempts == 1


def test_the_resume_maximum_is_configurable(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    limits(projects_dir, max_overload_resumes=0)
    loop, _ = make_loop([transcripts.implement(outcome="overloaded")])

    run = loop.start("demo")
    loop.wait("demo")

    paused = registry.get("demo").run_log.get_run(run.id)
    assert (paused.status, paused.reset_at) == (RunStatus.PAUSED, None)
    assert "after 0 automatic resumes" in (paused.reason or "")
    assert status(projects_dir) == "running"


def test_a_reviewer_overload_pauses_too(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    loop, _ = make_loop([transcripts.implement()], [transcripts.review("", outcome="overloaded")])

    run = loop.start("demo")
    loop.wait("demo")

    paused = registry.get("demo").run_log.get_run(run.id)
    assert (paused.status, paused.reason) == (
        RunStatus.PAUSED,
        "the reviewer's provider is overloaded; automatic resume 1 of 3",
    )


def summary_text(log: RunLog) -> str:
    return [
        e.payload["text"]
        for e in log.events_since(0, limit=100_000)
        if e.kind is EventKind.RUN_PHASE and e.payload["phase"] == "summary"
    ][-1]


@pytest.mark.integration
def test_unattended_resumes_without_a_person_and_reports_the_pauses(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    clock: ManualClock,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.run.unattended = True
    save_project(settings, projects_dir=projects_dir)
    ids = ("T01", "T02", "T03")
    files = [{f"{t.lower()}.py": "x = 1\n"} for t in ids]
    loop, _ = make_loop(
        [transcripts.implement(files[0], outcome="overloaded")]
        + [transcripts.implement(f) for f in files],
        [transcripts.review("approve", file=next(iter(f))) for f in files],
        integrator=Delivery(clock=clock),
    )

    loop.start("demo", "all")
    loop.wait("demo")
    fire(loop, clock, timedelta(minutes=5))

    log = registry.get("demo").run_log
    statuses = [load_ticket("demo", t, projects_dir=projects_dir).meta.status for t in ids]
    assert statuses == ["done"] * 3
    text = summary_text(log)
    assert "T01 done · 1 attempts" in text
    assert "paused 1× for a provider overload" in text

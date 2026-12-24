"""Problems with the rest of the product in the run loop (T120): sent back with their fix, or
left for the ticket that covers them. All agents are ``FakeRunner`` answers."""

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.agents import FakeRunner
from spoolhq.services.runloop import Delivery, left_for, review_report, ticket_history
from spoolhq.services.runs import AttemptKind, RunRegistry, RunStatus, attempt_files
from tests.conftest import commit_file
from tests.services.runloop.conftest import (
    LoopFactory,
    ManualClock,
    Merging,
    Transcripts,
    write_ticket,
)
from tests.services.runloop.test_unattended import configure, log_of, status

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

FIX = "Delete `hello` and import it from\n`shared.py` instead."


def problem(**fields: Any) -> dict[str, Any]:
    return {
        "kind": "duplicates",
        "file": "hello.py",
        "location": "hello",
        "against": {"file": "shared.py", "location": "say_hello"},
        "problem": "A second say_hello.",
        "fix": FIX,
        "covered_by": None,
        **fields,
    }


@pytest.fixture(autouse=True)
def shared(repo: Path) -> None:
    commit_file(repo, "shared.py", "def say_hello(): ...\n", "shared helper")


def run(loop: Any, ticket: str = "T01") -> None:
    loop.start("demo", "next", ticket)
    loop.wait("demo")


def test_a_problem_goes_back_with_its_fix_word_for_word(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    implementer = FakeRunner(
        [transcripts.implement({"hello.py": f"x = {n}\n"}, note="SECRET NOTE") for n in (1, 2)]
    )
    reviewer = FakeRunner(
        [transcripts.review("", product=[problem()]), transcripts.review("approve", product=[])]
    )
    loop, _ = make_loop(implementer, reviewer)
    run(loop)

    log = log_of(registry)
    first, second = log.list_attempts(1)
    assert log.get_run(1).status is RunStatus.DONE
    assert second.kind is AttemptKind.REVIEW_RETRY
    assert first.failure is not None
    assert first.failure["failed"] == ["product duplicates hello.py shared.py"]
    retry = implementer.calls[1][0]
    assert "### Problems with the rest of the product" in retry
    for text in ("A second say_hello.", "`hello.py`, `hello`", "`shared.py`, `say_hello`", FIX):
        assert text in retry
    prompt = reviewer.calls[1][0]
    assert "- T01 · Say hello T01 (running) ← this ticket" in prompt
    assert "SECRET NOTE" not in prompt and "Hello added." not in prompt

    [rejected, *_] = ticket_history(log, "T01").entries
    assert rejected.title == "Review rejected · duplicates hello.py"
    assert "A second say_hello." in rejected.texts[0].text and FIX in rejected.texts[0].text


def test_one_an_open_ticket_covers_merges_and_reaches_that_ticket(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    projects_dir: Path,
) -> None:
    implementer = FakeRunner([transcripts.implement(), transcripts.implement({"b.py": "y = 1\n"})])
    reviews = [
        transcripts.review("approve", product=[problem(covered_by="T02")]),
        transcripts.review("approve", file="b.py"),
    ]
    loop, _ = make_loop(implementer, reviews, integrator=Delivery(clock=clock))
    run(loop)
    assert status(projects_dir, "T01") == "done"
    assert left_for(log_of(registry), "T03") == ()
    shown = CliRunner().invoke(app, ["prompt", "show", "demo", "T02"]).output
    assert "1. From T01. " in shown

    run(loop, "T02")
    prompt = implementer.calls[1][0]
    assert "## Left for this ticket by earlier reviews" in prompt
    assert "1. From T01. " in prompt and FIX in prompt
    assert "Left for this ticket" not in implementer.calls[0][0]
    assert status(projects_dir, "T02") == "done"


def test_the_same_problem_twice_stops_for_no_progress(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    reviews = [transcripts.review("", product=[problem(problem=text)]) for text in ("a", "b")]
    loop, _ = make_loop([transcripts.implement()] * 2, reviews)
    run(loop)
    ended = log_of(registry).get_run(1)
    assert ended.status is RunStatus.BLOCKED
    assert (ended.reason or "").startswith("no progress: attempts 1 and 2 failed the same way")


def test_an_open_problem_is_never_merged_with_unverified_items(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    """And it is retried: only the unverified item alone would block at once."""
    configure(projects_dir, unattended_allow=["unverified_items"])
    merging = Merging()
    review = transcripts.review("", (True, None, True), product=[problem()])
    loop, _ = make_loop([transcripts.implement()] * 2, [review] * 2, integrator=merging)
    run(loop)
    assert merging.calls == []
    assert len(log_of(registry).list_attempts(1)) == 2
    assert status(projects_dir, "T01") == "blocked"


def test_the_resolver_sees_the_problem(
    make_loop: LoopFactory, transcripts: Transcripts, projects_dir: Path
) -> None:
    configure(projects_dir, resolve_blocks=True)
    decline = '<resolution>{"action": "decline", "reason": "the work"}</resolution>'
    work = [*[transcripts.implement()] * 2, transcripts.implement(final=decline)]
    implementer = FakeRunner(work)
    review = transcripts.review("", product=[problem()])
    loop, _ = make_loop(implementer, [review] * 2)
    run(loop)
    asked = implementer.calls[2][0]
    assert "problem with the rest of the product (duplicates): A second say_hello." in asked
    assert "`shared.py`, `say_hello`" in asked and FIX in asked


@pytest.mark.parametrize(
    "damage", [None, "not json", '{"product_problems": [{"covered_by": "T05"}]}']
)
def test_a_review_that_cant_be_read_is_skipped_with_a_log_line(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    caplog: pytest.LogCaptureFixture,
    damage: str | None,
) -> None:
    for ticket in ("T04", "T05"):
        write_ticket(project, ticket)
    review = transcripts.review("approve", product=[problem(covered_by="T05")])
    loop, _ = make_loop([transcripts.implement()] * 3, [review] * 3)
    for ticket in ("T01", "T02", "T03"):
        run(loop, ticket)
    log = log_of(registry)
    assert [left.ticket_id for left in left_for(log, "T05")] == ["T03", "T02", "T01"]
    path = attempt_files(project, log.list_attempts(2)[0])["review.json"]
    path.unlink()
    if damage is not None:
        path.write_text(damage, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert [left.ticket_id for left in left_for(log, "T05")] == ["T03", "T01"]
    assert "skipped the review of T02 (run 2)" in caplog.text


def test_at_most_ten_are_left_for_a_ticket(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    many = [problem(covered_by="T02", problem=f"p{n}") for n in range(12)]
    loop, _ = make_loop([transcripts.implement()], [transcripts.review("approve", product=many)])
    run(loop)
    assert len(left_for(log_of(registry), "T02")) == 10


def test_an_old_review_and_an_old_custom_prompt_still_work(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, project: Path
) -> None:
    (project / "prompts").mkdir(exist_ok=True)
    custom = "Review {{ ticket.id }}: {{ diff }}\n"
    (project / "prompts" / "reviewer.md.j2").write_text(custom, encoding="utf-8")
    reviewer = FakeRunner([transcripts.review("approve")])  # no product_problems
    loop, _ = make_loop([transcripts.implement()], reviewer)
    run(loop)
    log = log_of(registry)
    assert log.get_run(1).status is RunStatus.DONE
    assert reviewer.calls[0][0].startswith("Review T01: diff --git")
    path = attempt_files(project, log.list_attempts(1)[0])["review.json"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert review_report(data).product_problems == []
    del data["product_problems"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert review_report(data).product_problems is None
    assert left_for(log, "T02") == ()

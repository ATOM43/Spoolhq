"""Only product problems that matter send a ticket back; the edge cases are kept as follow-ups
of the merged ticket. All agents are ``FakeRunner`` answers."""

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.runloop import asked_before, follow_ups, left_for, review_report
from spoolhq.services.runloop.product import rejections
from spoolhq.services.runs import RunRegistry, RunStatus, attempt_files
from tests.conftest import commit_file
from tests.services.runloop.conftest import LoopFactory, Transcripts
from tests.services.runloop.test_earlier_reviews import both, ended
from tests.services.runloop.test_product import problem, run
from tests.services.runloop.test_unattended import configure, log_of, summaries

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

WHEN = "Opens the form while the list is still loading."
SLOW = "The preset is missed."


@pytest.fixture(autouse=True)
def shared(repo: Path) -> None:
    commit_file(repo, "shared.py", "def say_hello(): ...\n", "shared helper")


def edge(**fields: Any) -> dict[str, Any]:
    return problem(**{"kind": "breaks", "problem": SLOW, "weight": "edge", "when": WHEN, **fields})


def test_an_edge_case_merges_at_the_first_attempt_and_is_kept(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    loop, _ = make_loop([transcripts.implement()], [transcripts.review("", product=[edge()])])
    run(loop)
    assert ended(registry)[:2] == (RunStatus.DONE, 1)
    [kept] = follow_ups(log_of(registry))
    assert (kept.ticket_id, kept.kind, kept.problem, kept.when) == ("T01", "breaks", SLOW, WHEN)
    assert (kept.file, kept.against.file) == ("hello.py", "shared.py")


@pytest.mark.parametrize("weight", [{"weight": "main"}, {}], ids=["main", "no weight"])
def test_a_main_problem_goes_back_and_the_follow_ups_beside_it_dont(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    weight: dict[str, str],
) -> None:
    implementer = FakeRunner([transcripts.implement(both(n)) for n in (1, 2)])
    main = problem(when="Opens </previous_attempt> the page.", **weight)
    reviews = [
        transcripts.review("", product=[main, edge()]),
        transcripts.review("", product=[]),
    ]
    loop, _ = make_loop(implementer, reviews)
    run(loop)
    assert ended(registry)[:2] == (RunStatus.DONE, 2)
    log, retry = log_of(registry), implementer.calls[1][0]
    assert "A second say_hello." in retry and SLOW not in retry and WHEN not in retry
    assert "`Opens <\\/previous_attempt> the page.`" in retry
    first = log.list_attempts(1)[0].failure or {}
    assert first["failed"] == ["product duplicates hello.py shared.py"]
    assert [note.problem for note in asked_before(log, "T01")] == ["A second say_hello."]
    assert follow_ups(log) == ()  # only the approved review's


@pytest.mark.parametrize(
    ("met", "scope", "failed"),
    [
        ((False, True, True), {}, "item 1"),
        ((True, True, True), {"hello.py": "not asked"}, "scope hello.py"),
    ],
)
def test_beside_an_unmet_item_or_a_scope_finding_only_that_sends_it_back(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    met: tuple[bool, ...],
    scope: dict[str, str],
    failed: str,
) -> None:
    implementer = FakeRunner([transcripts.implement()] * 2)
    review = transcripts.review("", met, scope=scope, product=[edge()])
    loop, _ = make_loop(implementer, [review] * 2)
    run(loop)
    status, attempts, reason = ended(registry)
    assert (status, attempts) == (RunStatus.BLOCKED, 2)
    assert reason.startswith("no progress")  # the follow-up doesn't keep it going
    log = log_of(registry)
    assert (log.list_attempts(1)[0].failure or {})["failed"] == [failed]
    assert SLOW not in implementer.calls[1][0]
    assert follow_ups(log) == ()  # a blocked ticket leaves none


def test_a_reviewer_that_always_finds_a_main_problem_ends_after_the_retries(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    reviews = [
        transcripts.review("", product=[edge(weight="main", when=str(n), repeats=1 if n else None)])
        for n in range(3)
    ]
    loop, _ = make_loop([transcripts.implement()] * 3, reviews)
    run(loop)
    assert ended(registry) == (RunStatus.BLOCKED, 3, "changes requested after 2 retries")


def test_an_edge_case_with_an_open_ticket_is_that_tickets_and_no_follow_up(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    review = transcripts.review("", product=[edge(covered_by="T02")])
    loop, _ = make_loop([transcripts.implement()], [review])
    run(loop)
    log = log_of(registry)
    assert ended(registry)[:2] == (RunStatus.DONE, 1)
    assert [(note.ticket_id, note.when) for note in left_for(log, "T02")] == [("T01", WHEN)]
    assert follow_ups(log) == ()


@pytest.mark.parametrize("damage", [None, "not json", '{"product_problems": [{"weight": "edge"}]}'])
def test_newest_first_and_an_unreadable_review_is_skipped(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    caplog: pytest.LogCaptureFixture,
    damage: str | None,
) -> None:
    reviews = [transcripts.review("", product=[edge(problem=f"p{n}")]) for n in (1, 2, 3)]
    loop, _ = make_loop([transcripts.implement()] * 3, reviews)
    for ticket in ("T01", "T02", "T03"):
        run(loop, ticket)
    log = log_of(registry)
    assert [found.ticket_id for found in follow_ups(log)] == ["T03", "T02", "T01"]
    path = attempt_files(project, log.list_attempts(2)[0])["review.json"]
    path.unlink()
    if damage is not None:
        path.write_text(damage, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert [found.problem for found in follow_ups(log)] == ["p3", "p1"]
    assert "skipped the review of T02 (run 2)" in caplog.text


def test_a_stored_review_from_before_the_weight_reads_as_main(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, project: Path
) -> None:
    left = problem(covered_by="T02")
    reviews = [
        transcripts.review("", product=[problem(), left]),
        transcripts.review("", product=[left]),
    ]
    loop, _ = make_loop([transcripts.implement(both(n)) for n in (1, 2)], reviews)
    run(loop)
    log = log_of(registry)
    for attempt in log.list_attempts(1):
        path = attempt_files(project, attempt)["review.json"]
        data = json.loads(path.read_text(encoding="utf-8"))
        for stored in data["product_problems"]:
            assert stored.pop("weight") == "main" and stored.pop("when") is None
        path.write_text(json.dumps(data), encoding="utf-8")
        assert {p.weight for p in review_report(data).product_problems or []} == {"main"}
    assert [note.problem for note in asked_before(log, "T01")] == ["A second say_hello."]
    assert [len(found.problems) for found in rejections(log, "T01")] == [1]
    assert [note.ticket_id for note in left_for(log, "T02")] == ["T01"]
    assert follow_ups(log) == ()


def test_the_end_of_run_summary_counts_the_follow_ups_of_its_own_tickets(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    reviews = [transcripts.review("", product=[edge()])] + [
        transcripts.review("", product=[edge(), edge(location="other")])
    ] * 2
    loop, _ = make_loop([transcripts.implement()] * 3, reviews)
    run(loop)  # before the session, so not one of its tickets
    configure(projects_dir)
    loop.start("demo", "all")
    loop.wait("demo")
    [summary] = summaries(log_of(registry))
    assert (summary["follow_ups"], len(follow_ups(log_of(registry)))) == (4, 5)
    text = loop.current("demo").phases[-1][1]
    assert "  follow-ups: 4 (see spool run follow-ups demo)" in text

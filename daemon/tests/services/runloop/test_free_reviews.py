"""A review round that solved everything asked before is free (T129), what still counts, and
the limit that ends a ticket whose reviews always find something new."""

from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.projects import Limits
from spoolhq.services.runloop.machine import retries_used
from spoolhq.services.runloop.retries import most_reviews
from spoolhq.services.runs import AttemptKind, RunRegistry, RunStatus
from tests.conftest import commit_file
from tests.services.runloop.conftest import PASSING, LoopFactory, Transcripts, failing
from tests.services.runloop.test_earlier_reviews import ended
from tests.services.runloop.test_product import problem, run
from tests.services.runloop.test_resolver import limits
from tests.services.runloop.test_reviewing import last_review
from tests.services.runloop.test_unattended import log_of

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

ITEM_1, ITEM_2, BOTH = (False, True, True), (True, False, True), (False, False, True)
NEW = "each solved what the one before asked for, but found something new"


@pytest.fixture(autouse=True)
def shared(repo: Path) -> None:
    commit_file(repo, "shared.py", "def say_hello(): ...\n", "shared helper")


def used(registry: RunRegistry) -> int:
    return retries_used(log_of(registry), 1, AttemptKind.REVIEW_RETRY)


def test_three_reviews_each_solved_and_then_an_approval_merges(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    limits(projects_dir, review_retries=2)
    reviews = [
        transcripts.review("", ITEM_1),
        transcripts.review("", scope={"hello.py": "not asked"}),
        transcripts.review("", product=[problem()]),
        transcripts.review("approve", product=[]),
    ]
    loop, _ = make_loop([transcripts.implement()] * 4, reviews)
    run(loop)
    assert ended(registry)[:2] == (RunStatus.DONE, 4)
    assert used(registry) == 1  # only the one after the first review
    failures = [a.failure or {} for a in log_of(registry).list_attempts(1)]
    assert [f.get("progress", False) for f in failures] == [False, True, True, False]


@pytest.mark.parametrize("what", ["item", "not checked", "scope", "repeats"])
def test_what_stays_open_in_three_reviews_blocks_after_two_retries(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, what: str
) -> None:
    """Something else comes and goes, so no two attempts fail the same way."""
    scope, again = {"hello.py": "not asked"}, [problem(repeats=1)]
    rounds: dict[str, list[dict[str, Any]]] = {
        "item": [{"met": ITEM_1}, {"met": BOTH}, {"met": ITEM_1}],
        "not checked": [
            {"met": (None, False, True)},
            {"met": (None, True, True), "scope": scope},
            {"met": (None, False, True)},
        ],
        "scope": [{"scope": scope}, {"scope": scope, "met": ITEM_1}, {"scope": scope}],
        "repeats": [{"product": [problem()]}, {"product": again}, {"product": again}],
    }
    reviews = [transcripts.review("", **answer) for answer in rounds[what]]
    loop, _ = make_loop([transcripts.implement()] * 3, reviews)
    run(loop)
    status, attempts, reason = ended(registry)
    assert (status, attempts) == (RunStatus.BLOCKED, 3)
    assert reason.startswith("changes requested after 2 retries")


@pytest.mark.parametrize("number", [99, 0, "x"])
def test_an_unknown_number_is_ignored_and_noted(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    project: Path,
    number: Any,
) -> None:
    limits(projects_dir, review_retries=1, max_reviews=2)
    reviews = [
        transcripts.review("", product=[problem()]),
        transcripts.review("", product=[problem(problem="Another.", repeats=number)]),
    ]
    loop, _ = make_loop([transcripts.implement()] * 2, reviews)
    run(loop)
    assert ended(registry)[2] == f"changes requested after 2 reviews; {NEW}"
    [line] = last_review(project)["ignored"]
    assert line == (
        f"product problem (duplicates) in hello.py: repeats {number} ignored: "
        "no earlier review of this ticket asked for anything with that number"
    )


def test_the_reviewer_gets_the_numbers(make_loop: LoopFactory, transcripts: Transcripts) -> None:
    reviews = [
        transcripts.review("", product=[problem(), problem(problem="Another.")]),
        transcripts.review("approve", product=[]),
    ]
    loop, _ = make_loop([transcripts.implement()] * 2, reviews)
    run(loop)
    first, second = (call[0] for call in loop.agents.reviewer.calls)  # type: ignore[attr-defined]
    assert "1. the review of attempt 1 (duplicates): A second say_hello.\n   - in the" in second
    assert "2. the review of attempt 1 (duplicates): Another." in second
    assert "the number of the entry in `<asked_before>`" in second
    assert "`repeats`: always `null`" in first


def test_max_reviews_ends_a_ticket_that_always_makes_progress(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    limits(projects_dir, max_reviews=3)
    reviews = [transcripts.review("", met) for met in (ITEM_1, ITEM_2, ITEM_1)]
    loop, _ = make_loop([transcripts.implement()] * 3, reviews)
    run(loop)
    assert ended(registry) == (RunStatus.BLOCKED, 3, f"changes requested after 3 reviews; {NEW}")


def test_the_reason_says_so_only_when_every_round_solved_the_one_before(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    limits(projects_dir, max_reviews=4, review_retries=3)
    reviews = [
        transcripts.review("", ITEM_1),
        transcripts.review("", BOTH),
        transcripts.review("", scope={"hello.py": "not asked"}),
        transcripts.review("", ITEM_1),
    ]
    loop, _ = make_loop([transcripts.implement()] * 4, reviews)
    run(loop)
    assert ended(registry)[2] == "changes requested after 4 reviews (limits.max_reviews)"


def test_an_unblock_starts_the_reviews_again_and_its_first_rejection_counts(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    limits(projects_dir, review_retries=1, max_reviews=2)
    reviews = [transcripts.review("", met) for met in (ITEM_1, ITEM_2, ITEM_1, BOTH)]
    loop, _ = make_loop([transcripts.implement()] * 4, reviews)
    run(loop)
    assert ended(registry)[1] == 2
    loop.unblock("demo", "T01", "go on")
    loop.wait("demo")
    assert ended(registry) == (RunStatus.BLOCKED, 4, "changes requested after 1 retry")


def test_gates_that_fail_in_between_dont_break_the_comparison(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    limits(projects_dir, review_retries=1)
    reviews = [transcripts.review("", met) for met in (ITEM_1, ITEM_2)]
    gates = [PASSING, failing("t::a"), PASSING]
    loop, _ = make_loop(
        [transcripts.implement()] * 4, [*reviews, transcripts.review("approve")], gates=gates
    )
    run(loop)
    assert ended(registry)[:2] == (RunStatus.DONE, 4)


@pytest.mark.parametrize(
    ("retries", "most", "reviews"), [(2, 6, 6), (5, 3, 6), (0, 6, 1), (10, 20, 20), (2, 1, 3)]
)
def test_the_most_reviews_of_a_round(retries: int, most: int, reviews: int) -> None:
    assert most_reviews(Limits(review_retries=retries, max_reviews=most)) == reviews

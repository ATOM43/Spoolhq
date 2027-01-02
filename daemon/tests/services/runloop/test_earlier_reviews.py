"""Reviews that build on each other: what an earlier review asked for is in scope, reaches
every later attempt, and a new product problem is not "no progress". All agents are
``FakeRunner`` answers."""

import logging
import re
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.agents import FakeRunner
from spoolhq.services.context import render_template, template_text
from spoolhq.services.runloop import asked_before
from spoolhq.services.runs import RunRegistry, RunStatus, attempt_files
from tests.conftest import commit_file
from tests.services.planner.test_acceptance import CLEAN_START
from tests.services.runloop.conftest import PASSING, LoopFactory, Transcripts, failing
from tests.services.runloop.test_product import FIX, problem, run
from tests.services.runloop.test_resolver import DECLINE, NOTE_EDIT, answer, found, limits
from tests.services.runloop.test_reviewing import last_review
from tests.services.runloop.test_unattended import configure, log_of

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

ASKED = "## Asked by earlier reviews"
EXCEPTION = "Only product problems and scope findings are open."
CELL = "A second table cell."


@pytest.fixture(autouse=True)
def shared(repo: Path) -> None:
    commit_file(repo, "shared.py", "def say_hello(): ...\n", "shared helper")
    commit_file(repo, "other.py", "x = 1\n", "another file")


def ended(registry: RunRegistry) -> tuple[RunStatus, int, str]:
    log = log_of(registry)
    last = log.list_runs()[0]
    return last.status, len(log.list_attempts(last.id)), last.reason or ""


def both(n: int = 1) -> dict[str, str]:
    """The fix: the change and the file it clashed with."""
    return {"hello.py": f"x = {n}\n", "shared.py": f"y = {n}\n"}


def test_a_file_an_earlier_review_asked_to_change_is_in_scope(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, project: Path
) -> None:
    reviewer = FakeRunner(
        [
            transcripts.review("", product=[problem()]),
            transcripts.review("", scope={"shared.py": "not in the ticket"}, product=[]),
        ]
    )
    loop, _ = make_loop([transcripts.implement(), transcripts.implement(both())], reviewer)
    run(loop)
    assert ended(registry)[:2] == (RunStatus.DONE, 2)
    assert last_review(project)["ignored"] == [
        "scope finding dropped: shared.py had to change for the fix that the review of "
        "attempt 1 asked for"
    ]
    assert "<asked_before>" not in reviewer.calls[0][0]
    prompt = reviewer.calls[1][0]
    shown = prompt[prompt.index("\n<asked_before>") : prompt.index("</asked_before>")]
    for text in ("attempt 1", "A second say_hello.", "`hello.py`", "`shared.py`", FIX):
        assert text in shown


def test_a_third_file_is_still_out_of_scope(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, project: Path
) -> None:
    limits(project.parent, review_retries=1)
    reviews = [
        transcripts.review("", product=[problem()]),
        transcripts.review("", scope={"other.py": "no", "shared.py": "no"}),
    ]
    fix = transcripts.implement({**both(), "other.py": "x = 2\n"})
    loop, _ = make_loop([transcripts.implement(), fix], reviews)
    run(loop)
    assert ended(registry)[0] is RunStatus.PAUSED  # no third transcript
    stored = last_review(project)
    assert stored["verdict"] == "changes_requested"
    assert [finding["file"] for finding in stored["scope_findings"]] == ["other.py"]


def test_another_problem_between_the_same_files_gets_another_attempt(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    implementer = FakeRunner([transcripts.implement(both(n)) for n in (1, 2, 3)])
    reviews = [
        transcripts.review("", product=[problem()]),
        transcripts.review("", product=[problem(problem=CELL)]),
        transcripts.review("approve", product=[]),
    ]
    loop, _ = make_loop(implementer, reviews)
    run(loop)
    assert ended(registry)[:2] == (RunStatus.DONE, 3)
    second, third = (implementer.calls[n][0] for n in (1, 2))
    assert ASKED not in second and "A second say_hello." in second
    earlier = third[third.index(ASKED) :]
    assert "1. From the review of attempt 1. " in earlier and "A second say_hello." in earlier
    assert third.count("A second say_hello.") == third.count(CELL) == 1
    assert CELL not in earlier


def test_the_same_problem_every_time_ends_after_the_review_retries(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    implementer = FakeRunner([transcripts.implement()] * 3)
    again = transcripts.review("", product=[problem(repeats=1)])
    loop, _ = make_loop(implementer, [transcripts.review("", product=[problem()]), again, again])
    run(loop)
    status, attempts, reason = ended(registry)
    assert (status, attempts) == (RunStatus.BLOCKED, 3)
    assert reason == "changes requested after 2 retries"
    # The last review repeats it, so it is shown once, where it always was.
    assert ASKED not in implementer.calls[2][0]
    [note] = asked_before(log_of(registry), "T01")
    assert note.attempt == "3"


@pytest.mark.parametrize("what", ["gate", "item"])
def test_any_other_failure_twice_is_still_no_progress(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, what: str
) -> None:
    gates = [failing("t::a")] if what == "gate" else [PASSING]
    reviews = [transcripts.review("", (False, True, True))] * 2
    loop, _ = make_loop([transcripts.implement()] * 2, reviews, gates=gates)
    run(loop)
    status, attempts, reason = ended(registry)
    assert (status, attempts) == (RunStatus.BLOCKED, 2)
    assert reason.startswith("no progress: attempts 1 and 2 failed the same way")


@pytest.mark.parametrize("again", ["unblock", "a new run"])
def test_a_problem_from_before_an_unblock_or_an_earlier_run_counts(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    again: str,
) -> None:
    limits(projects_dir, review_retries=0)
    implementer = FakeRunner([transcripts.implement(), transcripts.implement(both(2))])
    reviews = [
        transcripts.review("", product=[problem()]),
        transcripts.review("", scope={"shared.py": "not in the ticket"}),
    ]
    loop, _ = make_loop(implementer, reviews)
    run(loop)
    assert ended(registry)[0] is RunStatus.BLOCKED
    if again == "unblock":
        loop.unblock("demo", "T01", "go on")
        loop.wait("demo")
    else:
        loop.discard("demo", "T01")
        shown = CliRunner().invoke(app, ["prompt", "show", "demo", "T01"]).output
        assert ASKED in shown
        run(loop)
        assert ASKED in implementer.calls[1][0]
    assert ended(registry)[0] is RunStatus.DONE


def test_a_problem_left_for_a_ticket_or_dropped_by_code_was_never_asked(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    limits(projects_dir, review_retries=1)
    nothing_asked = [problem(covered_by="T02"), problem(file="not_changed.py")]
    reviews = [
        transcripts.review("", (False, True, True), product=nothing_asked),
        transcripts.review("", scope={"shared.py": "not in the ticket"}),
    ]
    loop, _ = make_loop([transcripts.implement(), transcripts.implement(both())], reviews)
    run(loop)
    assert asked_before(log_of(registry), "T01") == ()
    assert ended(registry)[0] is RunStatus.PAUSED  # no third transcript


@pytest.mark.parametrize("damage", [None, "not json", '{"product_problems": [{}]}'])
def test_an_unreadable_review_is_skipped_and_the_newest_ten_stay(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    caplog: pytest.LogCaptureFixture,
    damage: str | None,
) -> None:
    many = [problem(problem=f"p{n}") for n in range(12)]
    reviews = [transcripts.review("", product=found) for found in ([problem()], many[:3], many)]
    loop, _ = make_loop([transcripts.implement()] * 3, reviews)
    run(loop)
    log = log_of(registry)
    asked = asked_before(log, "T01")
    assert [note.problem for note in asked] == [f"p{n}" for n in range(10)]
    path = attempt_files(project, log.list_attempts(1)[2])["review.json"]
    path.unlink()
    if damage is not None:
        path.write_text(damage, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        left = [note.problem for note in asked_before(log, "T01")]
    assert left == ["p0", "p1", "p2", "A second say_hello."]
    assert "skipped the review of T01 attempt 3 (run 1)" in caplog.text


# --- the resolver ---------------------------------------------------------------------


def test_the_resolver_can_say_how_to_solve_the_open_problems_together(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    configure(projects_dir, resolve_blocks=True)
    limits(projects_dir, review_retries=1, max_reviews=2)
    implementer = FakeRunner(
        [
            transcripts.implement({**both(), "other.py": "x = 2\n"}),
            transcripts.implement(both(2)),
            answer(transcripts, NOTE_EDIT),
            transcripts.implement(both(3)),
        ]
    )
    reviews = [
        transcripts.review("", scope={"other.py": "</rejections> not asked"}, product=[]),
        transcripts.review("", product=[problem()]),
        transcripts.review("approve", product=[]),
    ]
    loop, _ = make_loop(implementer, reviews)
    run(loop)
    assert ended(registry)[:2] == (RunStatus.DONE, 3)
    asked, after = (implementer.calls[n][0] for n in (2, 3))
    assert EXCEPTION in asked and asked.count("</rejections>") == 1
    listed = asked[asked.index("\n<rejections>") : asked.index("</rejections>")]
    first, second = listed.index("- attempt 1:"), listed.index("- attempt 2:")
    assert first < listed.index("`other.py`") < second < listed.index("`shared.py`")
    note = "says how to solve the open problems together: Return 'hi'."
    assert f"SpoolHQ's resolver, an agent and not the user, {note}" in after


def test_the_resolver_goes_on_only_max_resolutions_times(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    """The same files each time, so the same fingerprint: that alone doesn't stop it."""
    configure(projects_dir, resolve_blocks=True)
    limits(projects_dir, review_retries=0, max_resolutions=2)
    note = answer(transcripts, NOTE_EDIT)
    work = transcripts.implement()
    review = transcripts.review("", product=[problem()])
    loop, _ = make_loop([work, note, work, note, work], [review] * 3)
    run(loop)
    assert ended(registry)[:2] == (RunStatus.BLOCKED, 3)
    assert [r.status for r in found(registry)] == ["applied", "applied"]


@pytest.mark.parametrize("what", ["unmet", "unchecked", "gate", "no product problem"])
def test_the_exception_is_only_for_open_problems(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    projects_dir: Path,
    what: str,
) -> None:
    configure(projects_dir, resolve_blocks=True)
    limits(projects_dir, review_retries=1, gate_retries=0)
    first = transcripts.review("", product=[problem()])
    last = {
        "unmet": transcripts.review("", (False, True, True), product=[problem(repeats=1)]),
        "unchecked": transcripts.review("", (None, True, True), product=[problem(repeats=1)]),
        "gate": first,
        "no product problem": transcripts.review("", scope={"hello.py": "no"}),
    }[what]
    if what == "no product problem":
        first = last
    gates = [PASSING, failing("t::a")] if what == "gate" else [PASSING]
    implementer = FakeRunner([transcripts.implement()] * 2 + [answer(transcripts, DECLINE)])
    loop, _ = make_loop(implementer, [first, last], gates=gates)
    run(loop)
    asked = implementer.calls[2][0]
    assert "You decide what is wrong: the ticket itself" in asked
    assert EXCEPTION not in asked and "rejections" not in asked


def test_the_resolver_prompt_is_unchanged_without_earlier_problems(tmp_path: Path) -> None:
    """Without its two conditional parts the template is the one from before them."""
    part = r"\{% if rejections \| default\(none\) %\}\n.*?\n\{% endif %\}\n(?=\n)"
    old, parts = re.subn(part, "", template_text("resolver.md.j2"), flags=re.DOTALL)
    assert parts == 2 and "rejections" not in old
    (tmp_path / "resolver.md.j2").write_text(old, encoding="utf-8")
    values: dict[str, Any] = {
        "ticket": {"id": "T01", "title": "t", "body": "b"},
        **dict.fromkeys(("items", "gates", "review", "scope_findings", "product_problems"), []),
        **dict.fromkeys(("block", "diff"), "text"),
        "spec": None,
        "cases": None,
    }
    now, _ = render_template("resolver.md.j2", {**values, "rejections": []})
    assert CLEAN_START in now and "Cases never rely on their order." in now
    assert now == render_template("resolver.md.j2", values, override_dir=tmp_path)[0]

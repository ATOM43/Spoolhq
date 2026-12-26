"""What happened to a ticket (T116), read back from whole runs. All agents are fakes."""

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import LocalIntegrator, RunLoop, describe_history, ticket_history
from spoolhq.services.runloop.history import UNREADABLE, HistoryEntry
from spoolhq.services.runs import (
    AttemptKind,
    AttemptStatus,
    EventKind,
    RunLog,
    RunRegistry,
    RunStatus,
    attempt_files,
    record_failure,
    ticket_activity,
)
from spoolhq.services.tickets import load_ticket, save_ticket
from tests.conftest import commit_file
from tests.services.runloop.conftest import (
    PASSING,
    Hooked,
    LoopFactory,
    ManualClock,
    Transcripts,
    failing,
)
from tests.services.runloop.test_integration import hooked, on_first
from tests.services.runloop.test_notes_files import run
from tests.services.runloop.test_resolver import (
    DECLINE,
    ITEM_EDIT,
    NOTE_EDIT,
    REASONS,
    REJECT,
    blocked,
)
from tests.services.runloop.test_unattended import configure, log_of, status
from tests.services.runloop.test_unverified import CI, run_one
from tests.services.runloop.test_withdrawals import (
    PASS,
    START,
    UNFIXED,
    case_text,
    commit_cases,
    good,
    refused,
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

MET = (True, True, True)
BLOCK = "no progress: attempts 1 and 2 failed the same way, review (item 1)"


def entries(registry: RunRegistry, ticket_id: str = "T01") -> list[HistoryEntry]:
    return list(ticket_history(log_of(registry), ticket_id).entries)


def kinds(registry: RunRegistry) -> list[str]:
    return [entry.kind for entry in entries(registry)]


def one(registry: RunRegistry, kind: str) -> HistoryEntry:
    [found] = [entry for entry in entries(registry) if entry.kind == kind]
    return found


def texts(entry: HistoryEntry) -> list[tuple[str, str]]:
    return [(text.label, text.text) for text in entry.texts]


def shown_history() -> list[str]:
    """The history's lines in ``spool tickets show``."""
    shown = CliRunner().invoke(app, ["tickets", "show", "demo", "T01"])
    assert shown.exit_code == 0, shown.output
    return shown.output.split("\nHistory:\n")[1].split("\n\n")[0].splitlines()


@pytest.fixture
def gate_then_review(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock
) -> RunLoop:
    """The gates fail, the reviewer sends it back, then it merges."""
    reviews = [
        transcripts.review("x", (False, None, True), REASONS, scope={"hello.py": "not asked"}),
        transcripts.review("approve"),
    ]
    loop, _ = make_loop(
        [transcripts.implement() for _ in range(3)],
        reviews,
        gates=[failing("tests/t.py::test_a"), PASSING],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    return loop


@pytest.mark.usefixtures("gate_then_review")
def test_a_gate_failure_a_rejection_and_the_merge_in_order(registry: RunRegistry) -> None:
    gates, review, merged = entries(registry)
    assert (gates.kind, gates.attempt, gates.title) == ("gates_failed", 1, "Gates failed · test")
    assert (review.kind, review.attempt) == ("review_rejected", 2)
    assert review.title == "Review rejected · item 1, item 2, scope hello.py"
    assert texts(review) == [
        ("Item 1, not met", f"`hello()` exists in `hello.py`\n\n{REASONS[0]}"),
        ("Item 2, not checked", "A test covers hello\n\nok"),
        ("Outside the scope: hello.py", "not asked"),
    ]
    assert (merged.kind, merged.attempt) == ("merged", 3)
    [(_, commit)] = texts(merged)
    assert merged.title == f"Merged · {commit[:7]}"
    assert [e.ts for e in (gates, review, merged)] == sorted(e.ts for e in entries(registry))

    lines = shown_history()
    assert [line.split("  ", 2)[2] for line in lines] == [
        "run 1 #1  Gates failed · test",
        f"run 1 #2  {review.title}",
        f"run 1 #3  {merged.title}",
    ]
    assert lines[0].split()[0] == gates.ts


@pytest.mark.usefixtures("gate_then_review")
@pytest.mark.parametrize("content", [None, "{", "[]", '{"items": [{}]}', '{"items": 3}'])
def test_a_missing_or_damaged_review_leaves_its_entry(
    registry: RunRegistry, project: Path, content: str | None
) -> None:
    path = attempt_files(project, log_of(registry).list_attempts(1)[1])["review.json"]
    path.unlink()
    if content is not None:
        path.write_text(content, encoding="utf-8")
    review = one(registry, "review_rejected")
    assert review.title == "Review rejected · item 1, item 2, scope hello.py"
    assert texts(review) == [("Review", UNREADABLE)]
    assert len(entries(registry)) == 3


def test_gates_that_fail_on_the_merged_code(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    reviewer, _ = hooked(
        [transcripts.review("approve")] * 2,
        on_first(lambda: commit_file(repo, "other.py", "y = 1\n", "someone else")),
    )
    loop, _ = make_loop(
        [transcripts.implement(), transcripts.implement({"hello.py": "x = 2\n"})],
        reviewer,
        gates=[PASSING, failing("test_other.py::test_y"), PASSING],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    assert [e.title.split(" · ")[0] for e in entries(registry)] == ["Gates failed", "Merged"]
    assert (entries(registry)[0].title, entries(registry)[0].attempt) == ("Gates failed · test", 1)


# --- blocks, and who cleared them -----------------------------------------------------


def test_a_block_the_resolver_clears_with_a_note(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    configure(projects_dir, resolve_blocks=True, unattended_allow=["resolver_touched"])
    blocked(make_loop, transcripts, clock, NOTE_EDIT, then=(MET,))
    assert kinds(registry) == [
        *["review_rejected"] * 2,
        *["blocked", "resolver", "waived", "merged"],
    ]
    assert texts(one(registry, "blocked")) == [("Reason", BLOCK)]
    resolver = one(registry, "resolver")
    assert (resolver.title, resolver.attempt) == ("Resolver · sent the implementer a note", 2)
    assert texts(resolver) == [
        ("Why", "the ticket leaves it open"),
        ("Note to the implementer", "Return 'hi'."),
    ]
    waived = one(registry, "waived")
    assert waived.title == "Rule skipped · resolver_touched"
    assert texts(waived) == [
        ("Detail", "SpoolHQ's resolver changed unblock note"),
        ("Allowed by", "run.unattended_allow: resolver_touched"),
    ]


def test_a_change_shows_both_texts_and_its_commit(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    configure(projects_dir, resolve_blocks=True)
    blocked(make_loop, transcripts, clock, ITEM_EDIT, then=(MET,))
    resolver = one(registry, "resolver")
    assert resolver.title == "Resolver · changed item 1"
    assert texts(resolver)[:3] == [
        ("Why", "hello() cannot be both"),
        ("item 1, before", "`hello()` exists in `hello.py`"),
        ("item 1, after", "`hello()` exists\n  asserts: it exists"),
    ]
    assert [label for label, _ in texts(resolver)[3:]] == ["Commit"]


def test_a_resolver_that_declines_leaves_one_block_and_no_mark(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    configure(projects_dir, resolve_blocks=True)
    blocked(make_loop, transcripts, clock, DECLINE)
    assert kinds(registry) == [*["review_rejected"] * 2, "blocked", "resolver"]
    resolver = one(registry, "resolver")
    assert (resolver.title, texts(resolver)) == (
        "Resolver · declined",
        [("Why", DECLINE["reason"])],
    )
    assert ticket_activity(log_of(registry))["T01"].marks == ()


def test_a_resolver_that_crashes_failed_with_its_reason(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    configure(projects_dir, resolve_blocks=True)
    calls: list[Any] = []

    def crash(policy: Any) -> None:
        calls.append(policy)
        if len(calls) == 3:
            raise RuntimeError("the resolver's backend crashed")

    work = Hooked(FakeRunner([transcripts.implement(), transcripts.implement()]), crash)
    reviews = [transcripts.review("x", REJECT, REASONS)] * 2
    loop, _ = make_loop(work, reviews, integrator=LocalIntegrator(clock=clock))
    run(loop)
    resolver = one(registry, "resolver")
    assert resolver.title == "Resolver · failed"
    assert texts(resolver) == [("Why", "the resolver's backend crashed")]
    assert ticket_activity(log_of(registry))["T01"].marks == ()


def test_a_block_you_clear_with_a_note(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
) -> None:
    loop = blocked(make_loop, transcripts, clock)
    loop.agents = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
    )[0].agents
    note = "Use `hi`.\n\n<b>Not</b> **hello**."
    loop.unblock("demo", "T01", note)
    loop.wait("demo")
    assert kinds(registry) == [*["review_rejected"] * 2, "blocked", "unblocked", "merged"]
    assert texts(one(registry, "blocked")) == [("Reason", BLOCK)]
    assert texts(one(registry, "unblocked")) == [("Your note", note)]


def test_two_runs_the_first_discarded(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
) -> None:
    loop = blocked(make_loop, transcripts, clock)
    loop.discard("demo", "T01")
    loop.agents = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
    )[0].agents
    loop.start("demo", "next", "T01")
    loop.wait("demo")
    assert [(e.run_id, e.attempt, e.kind) for e in entries(registry)] == [
        (1, 1, "review_rejected"),
        (1, 2, "review_rejected"),
        (1, 2, "blocked"),
        (1, 2, "discarded"),
        (2, 3, "merged"),
    ]
    # The second run merged, so what the first one left isn't kept any more.
    assert one(registry, "discarded").title.endswith("commit, no longer kept")
    assert ticket_activity(log_of(registry))["T01"].marks == ()  # not the run that merged


def test_a_waiting_ticket_you_reject_with_a_note_then_approve(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    ticket.meta.review_required = True
    save_ticket("demo", ticket, projects_dir=projects_dir)
    loop, _ = make_loop(
        [transcripts.implement(), transcripts.implement({"hello.py": "x = 2\n"})],
        [transcripts.review("approve")] * 2,
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    assert kinds(registry) == []
    note = "Rename it.\n\n<b>Not</b> **hello**."
    loop.reject("demo", "T01", note)
    loop.wait("demo")
    assert kinds(registry) == ["rejected"]  # which is no approval
    loop.approve("demo", "T01")
    loop.wait("demo")

    assert kinds(registry) == ["rejected", "approved", "merged"]
    rejected, approved = one(registry, "rejected"), one(registry, "approved")
    assert (rejected.title, rejected.attempt) == ("Rejected by you", 1)
    assert texts(rejected) == [("Your note", note)]
    waited = "T01 needs you: review_required (the ticket is marked review_required)"
    assert (approved.title, approved.attempt) == ("Approved by you", 2)
    assert texts(approved) == [("It waited because", waited)]
    assert [line.split("  ", 3)[3] for line in shown_history()[:2]] == [
        "Rejected by you: Rename it. <b>Not</b> **hello**.",
        f"Approved by you: {waited}",
    ]
    assert ticket_activity(log_of(registry))["T01"].marks == ()


@pytest.mark.parametrize(
    ("said", "to", "expected"),
    [
        (None, RunStatus.RUNNING, ["approved"]),  # main was dirty: approving left no event
        (None, RunStatus.CANCELLED, ["approved"]),  # the authoring pass held it
        (None, RunStatus.DONE, []),  # its pull request was merged
        ({"message": "changes requested on PR #3", "pr_review": "x"}, RunStatus.RUNNING, []),
    ],
)
def test_what_counts_as_your_approval(
    tmp_path: Path, said: dict[str, str] | None, to: RunStatus, expected: list[str]
) -> None:
    with RunLog(tmp_path, daemon_instance="A") as log:
        run_id = log.start_run("T01").id
        log.set_run_status(run_id, RunStatus.AWAITING_APPROVAL, "main has uncommitted changes")
        if said is not None:
            log.append_event(run_id, EventKind.LOG, said)
        log.set_run_status(run_id, to)
        found = ticket_history(log, "T01").entries
    assert [e.kind for e in found] == expected
    assert all(texts(e)[0][1] == "main has uncommitted changes" for e in found)


# --- rules, cases, pauses -------------------------------------------------------------


def test_merged_with_unverified_items_names_the_rule_the_setting_and_the_items(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    configure(projects_dir, unattended_allow=["unverified_items"])
    run_one(make_loop, transcripts, clock)
    assert kinds(registry) == ["waived", "merged"]
    waived = one(registry, "waived")
    assert waived.title == "Rule skipped · unverified_items"
    assert texts(waived) == [
        ("Detail", "unverified items: 2"),
        ("Allowed by", "run.unattended_allow: unverified_items"),
        ("Item 2, not verified", "A test covers hello\n\ncan't tell"),
    ]
    assert ticket_activity(log_of(registry))["T01"].marks == ("unverified",)


def test_a_policy_asked_twice_shows_only_its_last_decision(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    configure(projects_dir, unattended_allow=["unverified_items"])
    loop = run_one(make_loop, transcripts, clock, file=CI)  # another rule: it waits
    assert status(projects_dir, "T01") == "awaiting_approval"
    assert kinds(registry) == ["waived"]
    configure(projects_dir, unattended_allow=[])  # taken back: a person's to accept too
    loop.approve("demo", "T01")
    loop.wait("demo")
    assert kinds(registry) == ["approved", "waived", "merged"]
    assert texts(one(registry, "waived"))[1:] == [
        (
            "Allowed by",
            "run.unattended_allow: unverified_items, at the review; a person decides the merge",
        ),
        ("Item 2, not verified", "A test covers hello\n\ncan't tell"),
    ]


def test_a_withdrawn_case_and_a_pause(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = PASS
    settings.gates.acceptance.start = START
    save_project(settings, projects_dir=projects_dir)
    commit_cases(repo, case_text(good("hello runs", 1), refused("rows link", 2)))
    loop, _ = make_loop(
        [transcripts.implement(outcome="usage_limit"), transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    loop.resume("demo")
    loop.wait("demo")
    assert sorted(kinds(registry)) == ["case_withdrawn", "merged", "paused"]
    assert texts(one(registry, "paused")) == [("Reason", "the implementer hit a usage limit")]
    case = one(registry, "case_withdrawn")
    assert case.title == "Case withdrawn · item 2"
    assert texts(case) == [("Case", "rows link"), ("Reason", UNFIXED)]


def test_a_reviewer_that_stopped_early_rejected_nothing(registry: RunRegistry) -> None:
    log = log_of(registry)
    first = log.start_attempt(log.start_run("T01").id, AttemptKind.INITIAL)
    record_failure(log, first, {"class": "agent_error", "failed": ["timed_out"]})
    log.finish_attempt(first.id, AttemptStatus.CHANGES_REQUESTED)
    assert entries(registry) == []


# --- limits ---------------------------------------------------------------------------


def test_the_newest_100_entries_and_each_text_cut(tmp_path: Path) -> None:
    with RunLog(tmp_path, daemon_instance="A") as log:
        run_id = log.start_run("T01").id
        for number in range(150):
            reason = f"{number} " + "x" * 3_000
            log.append_event(
                run_id, EventKind.RUN_STATUS, {"from": "running", "to": "paused", "reason": reason}
            )
        log.set_run_status(run_id, RunStatus.CANCELLED)
        history = ticket_history(log, "T01")
    assert (len(history.entries), history.hidden) == (100, 50)
    first, last = history.entries[0].texts[0].text, history.entries[-1].texts[0].text
    assert (first.split()[0], last.split()[0]) == ("50", "149")
    assert (len(first), first[-1]) == (2_000, "…")
    lines = describe_history(history)
    assert (len(lines), lines[:2]) == (102, ["History:", "  (50 older entries hidden)"])
    assert max(map(len, lines)) < 300


def test_text_is_kept_as_it_is_and_a_title_is_one_printable_line(tmp_path: Path) -> None:
    text = "<script>alert(1)</script>\n**bold** \x1b[31m"
    change = {"what": f'case "{text}"', "before": text, "after": None}
    found = {"attempt": 1, "fingerprint": "f", "block": "b", "commit": None, "ignored": [text]}
    with RunLog(tmp_path, daemon_instance="A") as log:
        payload = {**found, "status": "applied", "reason": text, "changes": [change]}
        log.append_event(log.start_run("T01").id, EventKind.RESOLUTION, payload)
        [entry] = ticket_history(log, "T01").entries
    assert entry.title == 'Resolver · changed case "<script>alert(1)</script> **bold** [31m"'
    assert [t.text for t in entry.texts] == [text, text, "(withdrawn)", text]

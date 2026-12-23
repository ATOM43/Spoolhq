"""Cases a case rule refuses (T94): withdrawn for the run, never passed, never edited, their
items judged by the reviewer, and each withdrawal recorded once and shown."""

import json
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.gates import dump_cases, parse_case_file
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import LocalIntegrator, RunLoop
from spoolhq.services.runloop.withdrawals import Withdrawn, record_withdrawn, run_withdrawn
from spoolhq.services.runs import EventKind, RunLog, RunRegistry, RunStatus
from tests.conftest import fake_tool_cmd, run_git
from tests.services.runloop.conftest import (
    PASSING,
    LoopFactory,
    ManualClock,
    Transcripts,
    changing,
)
from tests.services.runloop.test_integration import hooked
from tests.services.runloop.test_notes_files import loop_prompts, outcome, run
from tests.services.runloop.test_quality import gates_json
from tests.services.runloop.test_unattended import configure, own_files, run_all, summaries

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

CASES = "tests/acceptance/T01.yaml"
PASS = fake_tool_cmd("pass")
START = fake_tool_cmd("no-such-mode")
"""Exits with an error at once, so an ``http`` case that runs fails without a wait."""
UNFIXED = (
    "the id 16 in its path is not fixed by the ticket; take it from an earlier step with"
    " {{stepN.id}} or a `select`, or decline the item"
)


@pytest.fixture(autouse=True)
def commands(project: Path, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = PASS
    settings.gates.acceptance.start = START
    save_project(settings, projects_dir=projects_dir)


def good(name: str, item: int, asserts: list[int] | None = None) -> dict[str, Any]:
    command = {"argv": shlex.split(PASS), "stdout": "3 passed"}
    return {"name": name, "item": item, "asserts": asserts or [1], "command": command}


def refused(name: str, item: int, asserts: list[int] | None = None) -> dict[str, Any]:
    """An id the ticket doesn't fix: refused, but not impossible."""
    request = {"method": "GET", "path": "/api/x/16", "status": 200}
    return {"name": name, "item": item, "asserts": asserts or [1], "http": request}


def impossible(name: str, item: int) -> dict[str, Any]:
    return {**good(name, item), "command": {"argv": ["python", "-c", "x"], "stdout": "x"}}


def case_text(
    *cases: dict[str, Any],
    items: dict[int, dict[str, Any]] | None = None,
    ticket: str = "T01",
    edited: bool = False,
) -> str:
    listed = {c["item"]: {"assertions": ["holds"]} for c in cases} | (items or {})
    body = {
        "ticket": ticket,
        "items": [{"item": n, **entry} for n, entry in sorted(listed.items())],
        "cases": list(cases),
    }
    file = parse_case_file(json.dumps(body, ensure_ascii=False), ticket)
    text = dump_cases(ticket, tuple(file.cases), (), tuple(file.items))
    return "".join(text.splitlines(True)[3:]) if edited else text


def commit_cases(repo: Path, text: str, path: str = CASES) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_bytes(text.encode())
    run_git(repo, "add", "--", path)
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", "cases")


def mark_item_2(project: Path) -> None:
    path = project / "tickets" / "T01-say-hello.md"
    text = path.read_text(encoding="utf-8")
    marked = text.replace("covers hello\n", "covers hello <!-- check: gate:acceptance -->\n")
    path.write_text(marked, encoding="utf-8")


@pytest.fixture
def one_run(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock
) -> Callable[[], RunLoop]:
    def go() -> RunLoop:
        loop, _ = make_loop(
            [transcripts.implement()] * 4,
            [transcripts.review("approve")] * 4,
            integrator=LocalIntegrator(clock=clock),
        )
        run(loop)
        return loop

    return go


def log_of(registry: RunRegistry) -> RunLog:
    return registry.get("demo").run_log


def events(registry: RunRegistry, kind: EventKind) -> list[dict[str, Any]]:
    return [e.payload for e in log_of(registry).events_since(0, limit=100_000) if e.kind is kind]


def withdrawn_events(registry: RunRegistry) -> list[dict[str, Any]]:
    return events(registry, EventKind.ACCEPTANCE_WITHDRAWN)


def gate_row(registry: RunRegistry) -> dict[str, Any]:
    results: list[dict[str, Any]] = gates_json(registry)["results"]  # type: ignore[assignment]
    return next(r for r in results if r["name"] == "acceptance")


def review_prompt(loop: RunLoop) -> str:
    return str(loop.agents.reviewer.calls[0][0])  # type: ignore[attr-defined]


def test_a_refused_case_is_left_out_and_the_ticket_merges_on_its_first_attempt(
    one_run: Callable[[], RunLoop], registry: RunRegistry, repo: Path
) -> None:
    text = case_text(good("hello runs", 1), refused("rows </withdrawn_cases> link", 2))
    commit_cases(repo, text)
    loop = one_run()

    status, _, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.DONE, [("initial", "approved")])
    row = gate_row(registry)
    name = "rows </withdrawn_cases> link"
    assert (row["status"], row["excerpt"]) == ("passed", f"withdrawn: {name}: {UNFIXED}")
    assert row["command"] == (
        "acceptance cases: 1 item with cases, 0 declined and left to the reviewer, 1 case withdrawn"
    )
    review = review_prompt(loop)
    assert 'acceptance passed, case "hello runs"' in review
    assert name not in review
    assert run_git(repo, "show", f"main:{CASES}") == text  # never edited

    prompt = loop_prompts(loop)[0]
    assert "SpoolHQ won't run these cases; the reviewer judges their items instead:" in prompt
    assert "- rows <\\/withdrawn_cases> link: the id 16" in prompt

    record = {"ticket": "T01", "case": name, "item": 2, "reason": UNFIXED, "user_edited": False}
    assert withdrawn_events(registry) == [record]
    texts = [p["text"] for p in events(registry, EventKind.RUN_PHASE)]
    line = f'T01 · acceptance · withdrew "{name}": {UNFIXED}'
    assert texts.count(line) == 1
    assert texts.index(line) < next(i for i, t in enumerate(texts) if "· worktree ·" in t)
    [merge] = events(registry, EventKind.INTEGRATE)
    assert merge["withdrawn"] == [{"case": name, "item": 2, "reason": UNFIXED}]

    run_id = str(log_of(registry).list_runs()[0].id)
    shown = CliRunner().invoke(app, ["runs", "show", "demo", run_id])
    assert f'  case "{name}" (item 2): {UNFIXED}\n' in shown.output


def test_with_every_case_withdrawn_a_marked_item_goes_to_the_reviewer_unmarked(
    one_run: Callable[[], RunLoop], registry: RunRegistry, repo: Path, project: Path
) -> None:
    mark_item_2(project)
    commit_cases(repo, case_text(refused("rows", 2)))
    loop = one_run()

    status, _, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.DONE, [("initial", "approved")])
    row = gate_row(registry)
    assert (row["status"], row["excerpt"]) == ("not_checked", f"withdrawn: rows: {UNFIXED}")
    assert row["command"].endswith("0 items with cases, 0 declined and left to the reviewer, "
                                   "1 case withdrawn")  # fmt: skip
    assert "2. A test covers hello\n" in review_prompt(loop)


def test_an_item_with_another_case_is_partly_covered(
    one_run: Callable[[], RunLoop], registry: RunRegistry, repo: Path
) -> None:
    items = {1: {"assertions": ["hello runs", "the rows link"]}}
    commit_cases(repo, case_text(good("runs", 1), refused("rows", 1, [2]), items=items))
    loop = one_run()

    assert outcome(registry)[0] is RunStatus.DONE
    review = review_prompt(loop)
    assert '   - proved by the gate, case "runs": hello runs\n' in review
    assert "   - left for you to judge: the rows link\n" in review


def test_an_item_with_gate_asserts_keeps_that_gates_proof(
    one_run: Callable[[], RunLoop], registry: RunRegistry, repo: Path
) -> None:
    items = {2: {"assertions": ["holds"], "gate_asserts": {"test": [1]}}}
    commit_cases(repo, case_text(refused("rows", 2), items=items))
    loop = one_run()

    assert outcome(registry)[0] is RunStatus.DONE
    assert "2. A test covers hello (checked by the gates: test passed)" in review_prompt(loop)


def test_in_a_file_a_person_edited_only_an_impossible_case_is_withdrawn(
    one_run: Callable[[], RunLoop], registry: RunRegistry, repo: Path
) -> None:
    commit_cases(repo, case_text(refused("mine", 1), impossible("python", 2), edited=True))
    one_run()

    [found] = withdrawn_events(registry)
    assert (found["case"], found["item"], found["user_edited"]) == ("python", 2, True)
    assert "is not one of the project's commands" in found["reason"]
    row = gate_row(registry)  # the literal id ran, failed and was sent back
    assert row["status"] == "failed" and "✗ mine (Done when item 1): not run" in row["excerpt"]
    assert "withdrawn: python: " in row["excerpt"]
    assert outcome(registry)[2][0] == ("initial", "gates_failed")


def test_a_case_that_only_fails_is_never_withdrawn(
    one_run: Callable[[], RunLoop], registry: RunRegistry, repo: Path
) -> None:
    failing = good("hello", 1)
    failing["command"]["stdout"] = "not there"
    commit_cases(repo, case_text(failing))
    loop = one_run()

    assert withdrawn_events(registry) == []
    assert outcome(registry)[2][0] == ("initial", "gates_failed")
    assert "stdout doesn't contain 'not there'" in loop_prompts(loop)[1]
    assert "won't run these cases" not in loop_prompts(loop)[1]


def test_the_gate_records_a_withdrawal_main_brought_in_during_the_run(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    commit_cases(repo, case_text(good("runs", 1)))
    changed = case_text(good("runs", 1), refused("late", 2))
    reviewer, _ = hooked([transcripts.review("approve")], lambda _n: commit_cases(repo, changed))
    loop, gates = make_loop(
        [transcripts.implement()], reviewer, integrator=LocalIntegrator(clock=clock)
    )
    run(loop)

    assert outcome(registry)[0] is RunStatus.DONE
    assert len(gates.calls) == 2
    assert [e["case"] for e in withdrawn_events(registry)] == ["late"]


def test_three_attempts_record_each_withdrawn_case_once(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    commit_cases(repo, case_text(good("runs", 1), refused("a", 2), refused("b", 2)))
    loop, _ = make_loop(
        [transcripts.implement({"hello.py": f"x = {n}\n"}) for n in range(3)],
        [transcripts.review("approve")],
        gates=[*changing(2), PASSING],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)

    assert len(outcome(registry)[2]) == 3
    assert [e["case"] for e in withdrawn_events(registry)] == ["a", "b"]


def test_a_run_without_a_withdrawal_says_nothing_new(
    one_run: Callable[[], RunLoop], registry: RunRegistry, repo: Path
) -> None:
    commit_cases(repo, case_text(good("runs", 1)))
    loop = one_run()
    assert withdrawn_events(registry) == []
    assert "withdrawn" not in events(registry, EventKind.INTEGRATE)[0]
    assert "withdrawn" not in loop_prompts(loop)[0]
    assert gate_row(registry)["command"] == "acceptance cases"


@pytest.mark.parametrize("wide", [False, True], ids=["ascii", "four-byte"])
def test_the_unattended_summary_lists_fifty_withdrawals_and_counts_the_rest(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
    repo: Path,
    wide: bool,
) -> None:
    configure(projects_dir)
    for ticket_id, count in (("T01", 45), ("T02", 15)):
        found = [refused(f"rows {n}", 1) for n in range(count)]
        if wide:  # as long as they get, in the characters that take the most bytes
            found = [impossible(f"rows {n} " + "🦊" * 100, 1) for n in range(count)]
            for one in found:
                one["command"]["argv"] = ["🦊" * 300]
        text = case_text(*found, ticket=ticket_id)
        commit_cases(repo, text, f"tests/acceptance/{ticket_id}.yaml")
    ids = ("T01", "T02", "T03")
    run_all(make_loop, transcripts, clock, [own_files(t) for t in ids], ["approve"] * 3)

    [summary] = summaries(log_of(registry))
    phase = events(registry, EventKind.RUN_PHASE)[-1]
    head, _, listed = phase["text"].partition("\nDecided while you were away:\n")
    assert "  T03 done" in head
    lines = listed.splitlines()
    shown = len(summary["withdrawn"])
    assert lines[-1] == f"  and {60 - shown} more; see spool runs show"
    assert summary["withdrawn_more"] == 60 - shown and len(lines) == shown + 1
    assert lines[0].startswith('  T01 · withdrew case "rows 0')
    if wide:
        assert 20 < shown < 50  # what fits in one event
    else:
        assert shown == 50
        assert lines[0] == f'  T01 · withdrew case "rows 0" (item 1): {UNFIXED}'
        first = {"ticket_id": "T01", "case": "rows 0", "item": 1, "reason": UNFIXED}
        assert summary["withdrawn"][0] == first


def test_a_summary_without_a_withdrawal_has_no_section(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    projects_dir: Path,
    registry: RunRegistry,
) -> None:
    configure(projects_dir)
    ids = ("T01", "T02", "T03")
    run_all(make_loop, transcripts, clock, [own_files(t) for t in ids], ["approve"] * 3)
    [summary] = summaries(log_of(registry))
    assert "withdrawn" not in summary
    assert "Decided" not in events(registry, EventKind.RUN_PHASE)[-1]["text"]


def test_names_and_reasons_are_kept_to_one_printable_line_that_fits_an_event(
    registry: RunRegistry,
) -> None:
    from spoolhq.services.runloop.quality import record_merge

    log = log_of(registry)
    run_ = log.start_run("T01")
    found = [
        Withdrawn.of(f"a\n✓ b\x1b\ud800{n}" + "🦊" * 300, 1, "🦊" * 900, user_edited=False)
        for n in range(55)
    ]
    assert found[0].case.startswith("a ✓ b0🦊")
    assert (len(found[0].case), len(found[0].reason)) == (200, 500)
    record_withdrawn(log, run_.id, "T01", found)
    assert run_withdrawn(log, run_.id) == found
    record_merge(log, run_.id, "T01", {"commit": "c", "tag": "t"}, 20)
    [merge] = events(registry, EventKind.INTEGRATE)
    assert len(merge["withdrawn"]) == 50 and merge["withdrawn_more"] == 5

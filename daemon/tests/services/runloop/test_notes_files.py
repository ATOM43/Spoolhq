"""The notes files through a whole run: the run note, the guard and the writes at merge."""

import json
from pathlib import Path

import pytest

from spoolhq.services.notes import ROOT, notes_problems
from spoolhq.services.runloop import LocalIntegrator, RunLoop
from spoolhq.services.runs import RunRegistry, RunStatus, attempt_dir
from tests.conftest import commit_file, run_git
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts

AREAS = "general, api, data, ui, infra, testing"
START, END = "<!-- spoolhq:recent:start -->", "<!-- spoolhq:recent:end -->"


def run(loop: RunLoop) -> None:
    loop.start("demo", "next")
    loop.wait("demo")


def merge_one(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    *paths: Path,
    file: str = "hello.py",
) -> RunLoop:
    implement = list(paths) or [transcripts.implement()]
    reviews = [transcripts.review("approve", file=file)] * len(implement)
    loop, _ = make_loop(implement, reviews, integrator=LocalIntegrator(clock=clock))
    run(loop)
    return loop


def show(repo: Path, name: str) -> bytes:
    return run_git(repo, "show", f"main:{name}").encode("utf-8")


def outcome(registry: RunRegistry) -> tuple[RunStatus, str | None, list[tuple[str, str]]]:
    log = registry.get("demo").run_log
    final = log.list_runs()[0]
    attempts = [(a.kind.value, a.status.value) for a in log.list_attempts(final.id)]
    return final.status, final.reason, attempts


@pytest.mark.integration
def test_missing_notes_files_are_created_at_the_first_merge(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock, repo: Path
) -> None:
    claude_before = (repo / "CLAUDE.md").read_bytes() if (repo / "CLAUDE.md").exists() else None
    merge_one(make_loop, transcripts, clock)
    assert show(repo, "DECISIONS.md") == b"# Decisions\n"
    progress = show(repo, "PROGRESS.md").decode("utf-8")
    assert progress.startswith(f"# Progress\n\n{START}\n\n### T01 ")
    claude_after = (repo / "CLAUDE.md").read_bytes() if (repo / "CLAUDE.md").exists() else None
    assert claude_after == claude_before


@pytest.mark.integration
def test_existing_notes_files_keep_their_bytes(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock, repo: Path
) -> None:
    before, after = f"# Our log\n\nKept *exactly*  as is.\n\n{START}\n", f"{END}\nAnd below.\n"
    progress = before + after
    decisions = "# Why\n\nNone yet.\n"
    claude = "# Rules\n"
    commit_file(repo, "PROGRESS.md", progress, "progress")
    commit_file(repo, "DECISIONS.md", decisions, "decisions")
    commit_file(repo, "CLAUDE.md", claude, "claude")
    merge_one(make_loop, transcripts, clock)
    merged = show(repo, "PROGRESS.md")
    assert merged.startswith(f"{before}\n### T01 ".encode())
    assert merged.endswith(after.encode("utf-8"))
    assert show(repo, "DECISIONS.md") == decisions.encode("utf-8")
    assert show(repo, "CLAUDE.md") == claude.encode("utf-8")
    changed = run_git(repo, "show", "--name-only", "--format=", "main").split()
    assert "DECISIONS.md" not in changed and "CLAUDE.md" not in changed


@pytest.mark.integration
def test_two_decisions_land_in_their_area_files_with_index_lines(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock, repo: Path
) -> None:
    decisions = [
        {"area": "api", "title": "Routes are plural", "text": "Like the rest.\n# Not a heading"},
        {"area": "data", "title": "Dates in UTC", "text": "Always."},
    ]
    merge_one(make_loop, transcripts, clock, transcripts.implement(decisions=decisions))
    progress = show(repo, "PROGRESS.md").decode("utf-8")
    managed = progress.split(START)[1]
    assert managed.startswith("\n\n### T01 · Say hello T01 (2026-10-18)\n\nHello added.\n")
    assert show(repo, "DECISIONS.md").decode("utf-8") == (
        "# Decisions\n\n"
        "001 · Routes are plural · docs/decisions/api.md\n"
        "002 · Dates in UTC · docs/decisions/data.md\n"
    )
    api = show(repo, "docs/decisions/api.md").decode("utf-8")
    assert api.endswith("001. Routes are plural\n    Like the rest.\n     # Not a heading\n")
    data = show(repo, "docs/decisions/data.md").decode("utf-8")
    assert data.endswith("002. Dates in UTC\n    Always.\n")
    changed = run_git(repo, "show", "--name-only", "--format=", "main").split()
    assert {"PROGRESS.md", "DECISIONS.md", "docs/decisions/api.md"} <= set(changed)


@pytest.mark.integration
def test_a_merge_writes_the_full_note_and_the_summary_in_one_commit(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock, repo: Path
) -> None:
    note = transcripts.implement(note="Added hello.\nWith all the detail.", summary="Hello.")
    merge_one(make_loop, transcripts, clock, note)
    assert show(repo, "docs/progress/T01.md").decode("utf-8") == (
        "# T01 · Say hello T01 (2026-10-18)\n\nAdded hello.\nWith all the detail.\n"
    )
    managed = show(repo, "PROGRESS.md").decode("utf-8").split(START)[1]
    assert managed == f"\n\n### T01 · Say hello T01 (2026-10-18)\n\nHello.\n\n{END}\n"
    changed = run_git(repo, "show", "--name-only", "--format=", "main").split()
    assert {"PROGRESS.md", "docs/progress/T01.md"} <= set(changed)
    assert "docs/progress-archive.md" not in changed


@pytest.mark.integration
@pytest.mark.parametrize(
    ("summary", "message"),
    [
        (None, "The run note has no summary: add one of at most 80 words"),
        (
            " ".join(["word"] * 81),
            "The run note's summary has 81 words, over the 80-word limit; shorten it",
        ),
    ],
)
def test_a_missing_or_long_summary_goes_back_to_the_implementer(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    summary: str | None,
    message: str,
) -> None:
    bad = transcripts.implement(summary=summary)
    loop = merge_one(make_loop, transcripts, clock, bad, transcripts.implement())
    assert outcome(registry) == (
        RunStatus.DONE,
        None,
        [("initial", "error"), ("gate_retry", "approved")],
    )
    assert message in loop_prompts(loop)[1]


@pytest.mark.integration
def test_an_unknown_area_goes_back_with_the_allowed_list(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    repo: Path,
    registry: RunRegistry,
) -> None:
    wrong = transcripts.implement(decisions=[{"area": "billing", "title": "T", "text": ""}])
    loop = merge_one(make_loop, transcripts, clock, wrong, transcripts.implement())
    assert outcome(registry) == (
        RunStatus.DONE,
        None,
        [("initial", "error"), ("gate_retry", "approved")],
    )
    prompt = loop_prompts(loop)[-1]
    assert f"Unknown decision area 'billing'; use one of: {AREAS}" in prompt
    assert "SpoolHQ refused your last attempt" in prompt


@pytest.mark.integration
def test_a_missing_note_is_retried_then_blocks_with_the_fixed_message(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock, registry: RunRegistry
) -> None:
    missing = [transcripts.implement(final="Done, no note.") for _ in range(4)]
    loop = merge_one(make_loop, transcripts, clock, *missing)
    status, reason, attempts = outcome(registry)
    # The same failure twice: stopped for no progress, the other two retries unspent (T71).
    assert (status, reason) == (
        RunStatus.BLOCKED,
        "no progress: attempts 1 and 2 failed the same way, agent_error (run_note)",
    )
    assert attempts == [("initial", "error"), ("gate_retry", "error")]
    assert "The agent didn't return its run note." in loop_prompts(loop)[1]


@pytest.mark.integration
@pytest.mark.parametrize(
    "path",
    [
        "PROGRESS.md",
        "DECISIONS.md",
        "docs/progress-archive.md",
        "docs/progress/T01.md",
        "docs/decisions/api.md",
    ],
)
def test_an_agent_editing_a_notes_file_goes_back_to_the_agent(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    path: str,
) -> None:
    edits = transcripts.implement({path: "# Mine\n", "hello.py": "x = 1\n"})
    loop = merge_one(make_loop, transcripts, clock, edits, *[transcripts.implement()] * 3)
    status, reason, attempts = outcome(registry)
    message = (
        f"The agent edited notes files: {path}; put progress and decisions in the run note instead"
    )
    # The edit stays on the branch, so the retry is refused the same way: no progress.
    assert (status, reason) == (
        RunStatus.BLOCKED,
        "no progress: attempts 1 and 2 failed the same way, policy_denied (edit)",
    )
    assert attempts[0] == ("initial", "error")
    assert message in loop_prompts(loop)[1]
    assert run_git(repo, "log", "--format=%s", "main").splitlines()[0] != "T01: Say hello T01"


@pytest.mark.integration
def test_a_broken_index_blocks_the_ticket(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    commit_file(repo, "PROGRESS.md", f"{START}\n{END}\n", "markers")
    commit_file(repo, "DECISIONS.md", "001 · Gone · docs/decisions/general.md\n", "index")
    main = run_git(repo, "rev-parse", "main")
    decision = [{"area": "general", "title": "New", "text": "Why."}]
    merge_one(make_loop, transcripts, clock, transcripts.implement(decisions=decision))
    status, reason, _ = outcome(registry)
    assert status is RunStatus.BLOCKED
    assert reason == "The notes files don't match: DECISIONS.md: 1 has no entry in docs/decisions/"
    assert run_git(repo, "rev-parse", "main") == main


def loop_prompts(loop: RunLoop) -> list[str]:
    """The prompts the implementer got, oldest first."""
    implementer = loop.agents.implementer
    return [call[0] for call in implementer.calls]  # type: ignore[attr-defined]


@pytest.mark.integration
def test_a_file_over_the_line_limit_fails_the_gates_and_goes_back(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    big = "".join(f"x{i} = {i}\n" for i in range(600))
    too_long = transcripts.implement({"big.py": big})
    split = transcripts.implement({"big.py": "x = 1\n"})
    loop = merge_one(make_loop, transcripts, clock, too_long, split, file="big.py")
    message = "big.py: 600 lines, over the 500-line limit"
    status, _, attempts = outcome(registry)
    assert (status, attempts) == (
        RunStatus.DONE,
        [("initial", "gates_failed"), ("gate_retry", "approved")],
    )
    assert message in loop_prompts(loop)[1]
    log = registry.get("demo").run_log
    first = log.list_attempts(log.list_runs()[0].id)[0]
    gates = json.loads((attempt_dir(first.workspace, first) / "gates.json").read_text("utf-8"))
    assert [r["name"] for r in gates["results"]][-3:] == ["file_size", "test_guard", "secret_scan"]
    assert gates["failures"][-1]["output_excerpt"] == message


@pytest.mark.integration
def test_one_marker_blocks_the_ticket(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    commit_file(repo, "PROGRESS.md", f"{START}\n", "half")
    merge_one(make_loop, transcripts, clock)
    status, reason, _ = outcome(registry)
    assert status is RunStatus.BLOCKED
    assert reason == (
        "The notes files don't match: "
        "PROGRESS.md needs exactly one spoolhq:recent start and end marker"
    )


UI = "docs/decisions/ui.md"
KEEP = {
    "kind": "contradicts",
    "file": "hello.py",
    "location": "1",
    "against": {"file": UI, "location": "001"},
    "problem": "Decision 001 keeps the page.",
    "fix": "Keep the page.",
}


def decide_to_keep(repo: Path) -> None:
    commit_file(repo, "PROGRESS.md", f"# Progress\n\n{START}\n{END}\n", "progress")
    commit_file(repo, "DECISIONS.md", f"# Decisions\n\n001 · Keep /items · {UI}\n", "index")
    (repo / UI).parent.mkdir(parents=True)
    commit_file(repo, UI, "# Decisions · ui\n\n001. Keep /items\n    It is linked.\n", "ui")


@pytest.mark.integration
def test_real_case_3_a_ticket_replaces_a_decision_and_the_merge_marks_it(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
) -> None:
    decide_to_keep(repo)
    decision = {"area": "ui", "title": "No /items", "text": "Nobody used it."}
    review = transcripts.review("approve", product=[{**KEEP, "replaces_decision": 1}])
    loop, _ = make_loop(
        [transcripts.implement(decisions=[decision])],
        [review],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)

    assert outcome(registry) == (RunStatus.DONE, None, [("initial", "approved")])
    marked = "Keep /items (superseded by T01)"
    assert show(repo, "DECISIONS.md").decode("utf-8") == (
        f"# Decisions\n\n001 · {marked} · {UI}\n002 · No /items · {UI}\n"
    )
    assert show(repo, UI).decode("utf-8") == (
        f"# Decisions · ui\n\n001. {marked}\n    It is linked.\n"
        "    Superseded by T01: Say hello T01\n\n002. No /items\n    Nobody used it.\n"
    )
    assert notes_problems(repo, ROOT) == []
    changed = run_git(repo, "show", "--name-only", "--format=", "main").split()
    assert {"hello.py", "PROGRESS.md", "DECISIONS.md", UI} <= set(changed)  # one commit


@pytest.mark.integration
@pytest.mark.parametrize("number", [None, 99])
def test_without_a_known_decision_the_ticket_goes_back(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    number: int | None,
) -> None:
    decide_to_keep(repo)
    first = transcripts.review("changes", product=[{**KEEP, "replaces_decision": number}])
    loop, _ = make_loop(
        [transcripts.implement(), transcripts.implement({"b.py": "y = 1\n"})],
        [first, transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)

    status, _, attempts = outcome(registry)
    assert status is RunStatus.DONE
    assert attempts == [("initial", "changes_requested"), ("review_retry", "approved")]
    assert b"superseded" not in show(repo, "DECISIONS.md") + show(repo, UI)
    prompt = loop.agents.reviewer.calls[0][0]  # type: ignore[union-attr]
    assert "can never change `PROGRESS.md`, `DECISIONS.md`, `docs/progress/`" in prompt

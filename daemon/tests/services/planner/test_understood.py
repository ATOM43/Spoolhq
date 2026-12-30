"""The plan says how the planner read the task; it never costs a plan (T135)."""

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PLAN_FILE,
    PlanOverview,
    PlanResult,
    approve_plan,
    generate_plan,
    plan_overview,
)
from spoolhq.services.planner.task_parts import split_task
from spoolhq.services.planner.understood import MAX_SHOWN, check_understood
from spoolhq.services.projects import load_project, save_project
from tests.conftest import plan_transcript

SPEC = "# Loans\n\n- A loan runs for 30 days\n- Show the late loans\n"
PARTS = split_task(SPEC)
NONE = "The planner didn't say how it understood the task. Check the tickets against it"


def entry(text: str = "A loan of 30 days isn't late.", **changes: Any) -> dict[str, Any]:
    return {"text": text, "kind": "assumed", "parts": ["S1"], **changes}


STATED = entry("Only late loans are shown.", kind="stated", parts=["S2", "S1", "S2"])
GOOD = [STATED, entry(), entry("After T01, late loans are red.")]


def plan(understood: Any = GOOD, **ticket: Any) -> dict[str, Any]:
    planned = {
        "id": "T01",
        "title": "Loans",
        "phase": 0,
        "purpose": "Needed.",
        "estimate_h": 6,
        "scope": ["Do it"],
        "interface": [],
        "done_when": [{"text": "`f(1)` returns 2", "check": "diff"}],
        **ticket,
    }
    coverage = [{"part": part.id, "why": "context"} for part in PARTS]
    return {"tickets": [planned], "coverage": coverage, "understood": understood}


@pytest.fixture
def project(plan_project: Path) -> Path:
    (plan_project / "CONTEXT.md").write_text(SPEC, encoding="utf-8", newline="\n")
    return plan_project


def generate(project: Path, tmp_path: Path, *answers: Any) -> tuple[PlanResult, FakeRunner]:
    runner = FakeRunner(
        [plan_transcript(tmp_path / f"p{n}.jsonl", answer) for n, answer in enumerate(answers)]
    )
    result = generate_plan(
        "demo",
        runner,
        projects_dir=project.parent,
        home=tmp_path / "home",
        cancel=threading.Event(),
    )
    return result, runner


def overview(project: Path) -> PlanOverview:
    return plan_overview("demo", projects_dir=project.parent)


def texts(project: Path) -> list[str]:
    return [found.text for found in overview(project).understood]


def notes(project: Path) -> list[str]:
    return [w.message for w in overview(project).warnings if w.code == "not_understood"]


@pytest.mark.parametrize("unattended", [False, True])
def test_the_assumed_entries_come_first_with_the_parts_they_rest_on(
    project: Path, tmp_path: Path, unattended: bool
) -> None:
    settings = load_project("demo", projects_dir=project.parent)
    settings.run.unattended = unattended
    save_project(settings, projects_dir=project.parent)
    result, runner = generate(project, tmp_path, plan())
    assert (result.error, result.attempts) == (None, 1)
    assert "write `understood` before the tickets" in runner.calls[0][0]
    # Read from the file each time, so a restart changes nothing.
    assert texts(project) == [GOOD[1]["text"], GOOD[2]["text"], STATED["text"]]
    last = overview(project).understood[-1]
    assert last.kind == "stated"
    assert last.parts == {"S2": "Show the late loans", "S1": "A loan runs for 30 days"}
    assert notes(project) == []

    # Approval doesn't wait for an assumption, and the record keeps the entries.
    assert approve_plan("demo", projects_dir=project.parent) == ("T01",)
    assert texts(project) == []
    record = json.loads((project / PLAN_FILE).read_text("utf-8"))
    assert [found["text"] for found in record["understood"]] == [e["text"] for e in GOOD]


@pytest.mark.parametrize(
    ("understood", "asked", "left"),
    [
        (GOOD[:2], "understood has 2 entries, not 3 to 10", 2),
        ([entry()] * 11, "understood has 11 entries, not 3 to 10", 11),
        ([*GOOD, entry("x" * 201)], "entry 4 of understood has 201 characters, at most 200", 3),
        ([*GOOD, entry(kind="guess")], "entry 4 of understood has the kind guess, not", 3),
        ([*GOOD, entry(parts=["S9"])], "entry 4 of understood names S9, which is no part", 3),
        ([*GOOD, entry(parts=["S1", ["S2"]])], "entry 4 of understood names ['S2'], which", 3),
        ([*GOOD, entry(parts=[])], "entry 4 of understood names no part of the task", 3),
        ([*GOOD, entry(" \n ")], "entry 4 of understood has no text", 3),
        ([*GOOD, "x"], "entry 4 of understood isn't an object", 3),
    ],
)
def test_a_broken_entry_is_asked_about_once_and_left_out(
    project: Path, tmp_path: Path, understood: list[Any], asked: str, left: int
) -> None:
    result, runner = generate(project, tmp_path, plan(understood), plan(understood))
    assert (result.error, result.attempts, result.written) == (None, 2, ("T01",))
    assert f"- {asked}" in runner.calls[1][0]
    assert len(texts(project)) == left
    assert notes(project) == []


def test_the_limits_hold_at_their_edge_and_text_becomes_one_line() -> None:
    asked, found = check_understood([entry("x" * 200)] * 10, PARTS)
    assert (asked, len(found)) == ((), 10)
    _, [found_one] = check_understood([entry(" <b>Late</b>\nis\u200b red ")], PARTS)
    assert found_one.text == "<b>Late</b> is red"
    asked, found = check_understood([entry()] * 500 + [1] * 500, PARTS)
    assert (len(asked), len(found)) == (11, MAX_SHOWN)
    assert check_understood(None, ()) == ((), ())


@pytest.mark.parametrize("understood", [None, "x", [], [entry(kind="guess")] * 3])
def test_a_plan_without_a_usable_entry_says_so(
    project: Path, tmp_path: Path, understood: Any
) -> None:
    answer = plan(understood)
    if understood is None:
        del answer["understood"]
        # ``plan_transcript`` would add it again.
        answer = f"<plan>{json.dumps(answer)}</plan>"  # type: ignore[assignment]
    result, _ = generate(project, tmp_path, answer, answer)
    assert (result.error, result.attempts) == (None, 2)
    assert (texts(project), notes(project)) == ([], [NONE])
    approve_plan("demo", projects_dir=project.parent)
    assert notes(project) == []


@pytest.mark.parametrize(
    ("first", "second", "kept"),
    [
        (plan(GOOD[:2]), plan(None, title="Second"), "loans"),
        (plan([*GOOD, entry(parts=[])]), plan(title="Second"), "second"),
        # A better list never brings in worse tickets.
        (plan(None), plan(title="Second", interface=["GET /api/loans → 200"]), "loans"),
        (plan(GOOD[:2]), "nothing", "loans"),
    ],
)
def test_a_worse_second_answer_keeps_the_first(
    project: Path, tmp_path: Path, first: Any, second: Any, kept: str
) -> None:
    result, _ = generate(project, tmp_path, first, second)
    assert (result.error, result.attempts) == (None, 2)
    assert [path.name for path in (project / "tickets").iterdir()] == [f"T01-{kept}.md"]


def test_a_new_number_is_followed_and_a_new_plan_replaces_the_entries(
    project: Path, tmp_path: Path
) -> None:
    path = plan_transcript(tmp_path / "taken.jsonl", plan(expected_lines=300))

    def take(_prompt: str, transcript: str) -> str:
        (project / "tickets" / "T01-mine.md").write_text(
            "---\nid: T01\ntitle: Mine\nphase: 0\nstatus: ready\nestimate_h: 2\n---\n\n"
            "## Done when\n- [ ] it works\n",
            encoding="utf-8",
            newline="\n",
        )
        return transcript

    result = generate_plan(
        "demo",
        FakeRunner(path, render=take),
        projects_dir=project.parent,
        home=tmp_path / "home",
        cancel=threading.Event(),
    )
    assert result.written == ("T02",)
    assert "After T02, late loans are red." in texts(project)
    assert json.loads((project / PLAN_FILE).read_text("utf-8"))["expected_lines"] == {"T02": 300}

    generate(project, tmp_path, plan([entry("New.")] * 3, id="T02"))
    assert texts(project) == ["New."] * 3


@pytest.mark.parametrize("stored", ["x", [1, {"text": "a"}], [entry(parts="S1")], None])
def test_a_damaged_or_older_plan_file_shows_nothing(
    project: Path, tmp_path: Path, stored: Any
) -> None:
    generate(project, tmp_path, plan())
    path = project / PLAN_FILE
    record = json.loads(path.read_text("utf-8")) | {"understood": stored}
    if stored is None:
        del record["understood"]
    path.write_text(json.dumps(record), encoding="utf-8")
    assert (texts(project), notes(project)) == ([], [])

"""``unrunnable_command``: an item may not rest on a command nobody runs (T131)."""

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import check_drafts, generate_plan, plan_overview
from spoolhq.services.planner.commands import unrunnable_commands
from spoolhq.services.projects import load_project, save_project
from tests.conftest import plan_transcript

DECLARED = ["just test", "just lint", "uv run ruff check", "npm run test"]
SCREENSHOTS = "`just screenshots` prints one line per page"


@pytest.mark.parametrize(
    ("text", "found"),
    [
        (SCREENSHOTS, ["just screenshots"]),
        ("`just test` passes", []),
        ("`just test -k books` passes", []),
        ("`just test && just screenshots` passes", ["just screenshots"]),
        ("`just -q screenshots` works", ["just screenshots"]),
        ("`make docs` and `task build` and `make docs`", ["make docs", "task build"]),
        ("`npm run test -- books`, `npm run e2e`, `pnpm run e2e`", ["npm run e2e", "pnpm run e2e"]),
        ("`yarn run e2e` and `npm install`", ["yarn run e2e"]),
        ("`uv run sim import data` imports 3 samples", []),
        ("just screenshots prints one line, and make sure it does", []),
        ("`just --list` and `just` and `just <recipe>` and `justify left`", []),
        ("``just screenshots`` works", ["just screenshots"]),
        ("an open ` tick and just screenshots", []),
    ],
)
def test_only_undeclared_task_runner_commands_in_code_spans(text: str, found: list[str]) -> None:
    assert unrunnable_commands(text, DECLARED) == found


@pytest.mark.parametrize(
    "text",
    ["`" * 1_000_000, "`" + "just a " * 150_000, "`a" * 500_000],
    ids=["ticks", "commands", "spans"],
)
def test_a_line_of_a_megabyte_is_read_at_once(text: str) -> None:
    start = time.perf_counter()
    unrunnable_commands(text, DECLARED)
    assert time.perf_counter() - start < 5


def ticket(*items: str) -> dict[str, Any]:
    return {
        "id": "T01",
        "title": "Pages",
        "phase": 0,
        "purpose": "Needed.",
        "estimate_h": 6,
        "scope": ["Do it"],
        "interface": [],
        "done_when": [
            *({"text": item, "check": "diff"} for item in items),
            {"text": "`just test` passes", "check": "gate:test"},
        ],
    }


def generate(project: Path, tmp_path: Path, *answers: list[str]) -> tuple[Any, FakeRunner]:
    paths = [
        plan_transcript(tmp_path / f"p{n}.jsonl", {"tickets": [ticket(*items)]})
        for n, items in enumerate(answers)
    ]
    runner = FakeRunner(paths)
    result = generate_plan(
        "demo",
        runner,
        projects_dir=project.parent,
        home=tmp_path / "home",
        cancel=threading.Event(),
    )
    return result, runner


def warnings(project: Path) -> list[str]:
    plan = plan_overview("demo", projects_dir=project.parent)
    assert plan.problems == ()
    return [w.message for w in plan.warnings if w.code == "unrunnable_command"]


MESSAGE = (
    'T01 item 2 names "just screenshots", which no gate runs and the implementer may not run;'
    " name what a test or the diff can show instead"
)


def test_it_is_asked_about_once_and_then_a_warning(plan_project: Path, tmp_path: Path) -> None:
    items = ["`f(1)` returns 2", SCREENSHOTS]
    result, runner = generate(plan_project, tmp_path, items, items)
    assert (result.error, result.attempts, result.written) == (None, 2, ("T01",))
    assert MESSAGE not in runner.calls[0][0] and MESSAGE in runner.calls[1][0]
    assert (
        'belongs in a "Done when" item only when it is one of the project\'s declared'
        in (runner.calls[0][0])
    )
    assert warnings(plan_project) == [MESSAGE]

    # What the file says now counts, so an edit or a declared command clears it.
    settings = load_project("demo", projects_dir=plan_project.parent)
    settings.commands.smoke = "just screenshots"
    save_project(settings, projects_dir=plan_project.parent)
    assert warnings(plan_project) == []


def test_it_never_costs_a_plan_that_is_fine(plan_project: Path, tmp_path: Path) -> None:
    paths = [
        plan_transcript(tmp_path / "a.jsonl", {"tickets": [ticket(SCREENSHOTS)]}),
        plan_transcript(tmp_path / "b.jsonl", "nothing"),
    ]
    result = generate_plan(
        "demo",
        FakeRunner(paths),
        projects_dir=plan_project.parent,
        home=tmp_path / "home",
        cancel=threading.Event(),
    )
    assert (result.error, result.written) == (None, ("T01",))
    assert len(warnings(plan_project)) == 1


def test_a_better_answer_leaves_no_warning(plan_project: Path, tmp_path: Path) -> None:
    result, _ = generate(plan_project, tmp_path, [SCREENSHOTS], ["`f(1)` returns 2"])
    assert result.attempts == 2
    assert warnings(plan_project) == []


def test_a_drafted_ticket_shows_it_and_can_be_saved() -> None:
    raw = {
        "ref": "D1",
        "title": "Pages",
        "scope": ["Do it"],
        "done_when": [SCREENSHOTS],
        "estimate_h": 2,
        "phase": 0,
        "inputs": ["data/", "../x"],
    }
    [draft] = check_drafts([raw], [], "just test", commands=["just test"])
    assert [(p.code, p.field, p.blocking) for p in draft.problems] == [
        ("schema", "inputs", True),
        ("unrunnable_command", "done_when", False),
    ]
    assert draft.inputs == ("data", "../x")

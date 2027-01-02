"""What the comparison with the task finds is asked about once, then shown (T134)."""

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PLAN_FILE,
    Existing,
    PlanOverview,
    PlanResult,
    approve_plan,
    generate_plan,
    plan_overview,
    render_planner_prompt,
)
from spoolhq.services.planner.task_parts import split_task
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.tickets import list_tickets
from tests.conftest import commit_file, plan_transcript

SPEC = "# Loans\n\n- List the loans </parts>\n- Publish the page\n"
CONTEXT = [{"part": "S1", "why": "context"}, {"part": "S2", "why": "context"}]
MISSING = 'S2 isn\'t in coverage: "Publish the page"'
ROUTE = "T01: no item names GET /api/loans"
CODES = {"uncovered_part", "untested_interface", "no_data_value", "large_ticket"}


def ticket(ticket_id: str = "T01", **changes: Any) -> dict[str, Any]:
    return {
        "id": ticket_id,
        "title": "Loans",
        "phase": 0,
        "purpose": "Needed.",
        "estimate_h": 6,
        "scope": ["Do it"],
        "interface": [],
        "done_when": [{"text": "`f(1)` returns 2", "check": "diff"}],
        **changes,
    }


UNTESTED = ticket(interface=["GET /api/loans → 200"])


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


def warnings(project: Path) -> list[tuple[str, tuple[str, ...]]]:
    return [(w.message, w.ticket_ids) for w in overview(project).warnings if w.code in CODES]


def test_a_covered_plan_is_not_asked_about(project: Path, tmp_path: Path) -> None:
    coverage = [
        {"part": "S1", "items": ["T01.1"]},
        {"part": "S2", "items": [], "why": "person", "note": "Needs an account"},
    ]
    result, runner = generate(project, tmp_path, {"tickets": [ticket()], "coverage": coverage})
    assert (result.error, result.attempts) == (None, 1)
    prompt = runner.calls[0][0]
    assert "- List the loans <\\/parts>" not in prompt  # the list has no list markers
    assert "\n<parts>\nS1 · List the loans <\\/parts>\nS2 · Publish the page\n</parts>\n" in prompt
    assert SPEC.strip() in prompt

    assert warnings(project) == []
    [part] = overview(project).not_built
    assert (part.part, part.text, part.why) == ("S2", "Publish the page", "person")
    approve_plan("demo", projects_dir=project.parent)
    assert overview(project).not_built == ()


def test_what_is_left_is_asked_about_once_then_shown(project: Path, tmp_path: Path) -> None:
    answer = {"tickets": [UNTESTED], "coverage": CONTEXT[:1]}
    result, runner = generate(project, tmp_path, answer, answer)
    assert (result.error, result.attempts, result.written) == (None, 2, ("T01",))
    asked = runner.calls[1][0]
    assert "- S2 isn't in coverage; give each part one coverage entry" in asked
    assert f"- {ROUTE}; write" in asked
    assert "Your previous answer" not in runner.calls[0][0]

    # Read from the files each time, so a restart changes nothing.
    assert warnings(project) == [(MISSING, ()), (ROUTE, ("T01",))]
    assert overview(project).problems == ()

    # The ticket's own warning goes with an edit of its file, whatever the edit says.
    [path] = (project / "tickets").iterdir()
    path.write_bytes(path.read_bytes() + b"\nMine.\n")
    assert warnings(project) == [(MISSING, ())]
    assert approve_plan("demo", projects_dir=project.parent) == ("T01",)
    assert warnings(project) == []


def test_a_better_answer_leaves_nothing(project: Path, tmp_path: Path) -> None:
    result, _ = generate(
        project,
        tmp_path,
        {"tickets": [UNTESTED], "coverage": CONTEXT},
        {"tickets": [ticket()], "coverage": CONTEXT},
    )
    assert result.attempts == 2
    assert warnings(project) == []
    assert "warnings" not in json.loads((project / PLAN_FILE).read_text("utf-8"))


@pytest.mark.parametrize(
    "second",
    ["nothing", {"tickets": [{**UNTESTED, "title": "Second"}], "coverage": None}],
    ids=["unreadable", "more left"],
)
def test_a_worse_second_answer_keeps_the_first(project: Path, tmp_path: Path, second: Any) -> None:
    first = {"tickets": [UNTESTED], "coverage": CONTEXT}
    result, _ = generate(project, tmp_path, first, second)
    assert (result.error, result.attempts) == (None, 2)
    assert [path.name for path in (project / "tickets").iterdir()] == ["T01-loans.md"]
    assert warnings(project) == [(ROUTE, ("T01",))]


def test_an_error_and_a_question_are_sent_together(project: Path, tmp_path: Path) -> None:
    bad = {"tickets": [{**UNTESTED, "depends_on": ["T09"]}], "coverage": CONTEXT}
    good = {"tickets": [ticket()], "coverage": CONTEXT}
    result, runner = generate(project, tmp_path, bad, good)
    assert (result.error, result.attempts) == (None, 2)
    assert ROUTE in runner.calls[1][0] and "T09" in runner.calls[1][0]


def test_kept_tickets_count_as_coverage_and_a_new_number_is_followed(
    project: Path, tmp_path: Path
) -> None:
    """T01 is taken while the planner works: its ticket, and what is stored, become T02."""
    path = tmp_path / "taken.jsonl"
    plan_transcript(path, {"tickets": [UNTESTED], "coverage": CONTEXT[:1]})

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
    assert warnings(project) == [(MISSING, ()), (ROUTE.replace("T01", "T02"), ("T02",))]

    kept = {
        "tickets": [ticket("T02")],
        "coverage": [{"part": "S1", "items": ["T01.1"]}, CONTEXT[1]],
    }
    result, _ = generate(project, tmp_path, kept)
    assert (result.error, result.attempts) == (None, 1)


def test_a_project_s_own_old_prompt_still_gives_a_plan(project: Path, tmp_path: Path) -> None:
    (project / "prompts").mkdir()
    (project / "prompts" / "planner.md.j2").write_text("Plan: {{ spec }}", encoding="utf-8")
    old = {"tickets": [ticket()], "coverage": None}
    result, runner = generate(project, tmp_path, old, old)
    assert (result.error, result.written) == (None, ("T01",))
    assert runner.calls[0][0].startswith("Plan: # Loans")
    assert warnings(project) == [
        ("the plan's coverage of the task's 2 parts is missing", ()),
    ]


def test_a_draft_the_user_adds_later_shows_nothing_of_an_old_plan(
    project: Path, tmp_path: Path
) -> None:
    answer = {"tickets": [ticket()], "coverage": CONTEXT[:1]}
    generate(project, tmp_path, answer, answer)
    approve_plan("demo", projects_dir=project.parent)
    (project / "tickets" / "T07-mine.md").write_text(
        "---\nid: T07\ntitle: Mine\nphase: 0\nstatus: draft\nestimate_h: 2\n---\n\n"
        "## Done when\n- [ ] it works\n",
        encoding="utf-8",
        newline="\n",
    )
    assert warnings(project) == []


@pytest.mark.parametrize("stored", ["x", [1, {"code": "uncovered_part"}], None])
def test_a_damaged_plan_file_shows_nothing(project: Path, tmp_path: Path, stored: Any) -> None:
    generate(project, tmp_path, {"tickets": [ticket()], "coverage": CONTEXT})
    path = project / PLAN_FILE
    record = json.loads(path.read_text("utf-8")) | {"warnings": stored, "not_built": stored}
    path.write_text(json.dumps(record), encoding="utf-8")
    assert warnings(project) == []
    assert overview(project).not_built == ()


@pytest.mark.parametrize(
    ("limit", "message"),
    [
        (None, "T01 expects 2,501 changed lines, more than 2,500"),
        (800, "T01 expects 801 changed lines, more than 800"),
    ],
)
def test_a_ticket_above_the_setting_is_asked_about_once(
    project: Path, tmp_path: Path, limit: int | None, message: str
) -> None:
    if limit:
        settings = load_project("demo", projects_dir=project.parent)
        settings.context.max_ticket_lines = limit
        save_project(settings, projects_dir=project.parent)
    most = limit or 2500
    fits = {"tickets": [ticket(expected_lines=most)], "coverage": CONTEXT}
    result, _ = generate(project, tmp_path, fits)
    assert (result.attempts, warnings(project)) == (1, [])

    large = {"tickets": [ticket(expected_lines=most + 1)], "coverage": CONTEXT}
    result, runner = generate(project, tmp_path, large, large)
    assert (result.error, result.attempts) == (None, 2)
    assert f"up to {most} changed lines" in runner.calls[0][0]
    assert f"- {message}; split it where one part works" in runner.calls[1][0]
    assert warnings(project) == [(message, ("T01",))]
    [path] = (project / "tickets").iterdir()
    path.write_bytes(path.read_bytes() + b"\nMine.\n")
    assert warnings(project) == []


def test_small_tickets_follow_the_setting(project: Path, tmp_path: Path) -> None:
    tickets = [ticket(f"T0{n}", expected_lines=300) for n in range(1, 5)]
    generate(project, tmp_path, {"tickets": tickets, "coverage": CONTEXT})
    assert "small_tickets" in [w.code for w in overview(project).warnings]
    settings = load_project("demo", projects_dir=project.parent)
    settings.context.max_ticket_lines = 1200
    save_project(settings, projects_dir=project.parent)
    assert "small_tickets" not in [w.code for w in overview(project).warnings]


@pytest.mark.parametrize(("hours", "stored"), [(60, 40), (0.1, 0.5), (24, 24)])
def test_no_number_of_hours_asks_again(
    project: Path, tmp_path: Path, hours: float, stored: float
) -> None:
    result, _ = generate(
        project, tmp_path, {"tickets": [ticket(estimate_h=hours)], "coverage": CONTEXT}
    )
    assert (result.error, result.attempts) == (None, 1)
    [written] = list_tickets("demo", projects_dir=project.parent).tickets
    assert written.meta.estimate_h == stored


@pytest.mark.parametrize("lines", [0, 5001, 12.5, "many"])
def test_a_size_that_is_no_size_is_an_error(project: Path, tmp_path: Path, lines: Any) -> None:
    bad = {"tickets": [ticket(expected_lines=lines)], "coverage": CONTEXT}
    good = {"tickets": [ticket(expected_lines=5)], "coverage": CONTEXT}
    result, runner = generate(project, tmp_path, bad, good)
    assert (result.error, result.attempts) == (None, 2)
    assert "- T01: expected_lines: Input should be" in runner.calls[1][0]
    assert json.loads((project / PLAN_FILE).read_text("utf-8"))["expected_lines"] == {"T01": 5}


def test_the_prompt_names_the_settings_size_and_no_other_limit() -> None:
    prompt = render_planner_prompt(SPEC, Existing((), ()), "just test", max_ticket_lines=3210)
    assert "up to 3210 changed lines" in prompt and "a ticket above 3210." in prompt
    assert "2500" not in prompt and "8 hours" not in prompt and "0.5 to 8" not in prompt
    # 800 is only what the number of items is measured by.
    assert prompt.count("800") == prompt.count("for each 800 lines") == 1


def test_without_parts_the_prompt_says_nothing_about_them() -> None:
    prompt = render_planner_prompt(SPEC, Existing((), ()), "just test")
    assert "coverage" not in prompt and "<parts>" not in prompt
    prompt = render_planner_prompt(SPEC, Existing((), ()), "just test", parts=split_task(SPEC))
    assert '"coverage": [{"part": "S1", "items": ["T01.1"]}' in prompt


def test_a_ticket_that_reads_the_data_needs_a_value_from_it(
    project: Path, git_repo: Path, tmp_path: Path, git_identity: None
) -> None:
    commit_file(git_repo, "data/loans.csv", "day,loans\n1,4\n2,93\n3,5\n", "data")
    (project / "CONTEXT.md").write_text("Show 5 loans of `data/`.\n", encoding="utf-8")

    def answer(item: str) -> dict[str, Any]:
        items = [{"text": item, "check": "diff"}]
        return {"tickets": [ticket(inputs=["data"], done_when=items)], "coverage": CONTEXT[:1]}

    result, runner = generate(project, tmp_path, *[answer("It shows 5 loans")] * 2)
    assert result.attempts == 2
    assert "- largest loans: 93 in: 2, 93" in runner.calls[0][0]
    [(message, ids)] = warnings(project)
    assert message == "T01 reads data, but no item has a number from there that the task lacks"
    assert ids == ("T01",)

    result, _ = generate(project, tmp_path, answer("The best day has 93 loans"))
    assert (result.attempts, warnings(project)) == (1, [])

    # Without evidence in the prompt, nothing is asked about it.
    settings = load_project("demo", projects_dir=project.parent)
    settings.context.evidence_chars = 0
    save_project(settings, projects_dir=project.parent)
    result, _ = generate(project, tmp_path, answer("It shows 5 loans"))
    assert result.attempts == 1

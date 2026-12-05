"""The authoring pass: its prompt, how its answer is checked, and the retry."""

import threading
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import Case, CaseError, Declined
from spoolhq.services.planner import author_cases, check_answer
from spoolhq.services.planner.acceptance import render_acceptance_prompt
from spoolhq.services.planner.evidence import Source
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.tickets import Ticket, parse_ticket
from tests.conftest import plan_transcript

TICKET = """\
---
id: T03
title: Compare two revisions
phase: 1
depends_on: []
status: ready
estimate_h: 2
needs_examples: ''
---

## Scope
GET /api/compare returns both revisions of a part.

## Done when
- [ ] GET /api/compare?a=rev1&b=rev2 returns 200 and identifies both revisions
- [ ] `uv run sim list` prints rev1's mass, 2.5 kg
- [ ] `just test` passes
"""
HTTP = (
    "  - name: compare\n    item: 1\n    http: {method: GET, path: /api/compare?a=rev1&b=rev2,"
    " status: 200, json: {a: {revision: rev1}}}\n"
)
COMMAND = "  - name: list\n    item: 2\n    command: {argv: [uv, run, sim, list], stdout: 2.5 kg}\n"
COMMANDS = ["uv run sim", "just test"]


def ticket() -> Ticket:
    return parse_ticket(TICKET, "T03-compare.md")


def answer(body: str) -> str:
    return f"Here they are.\n<cases>\n{body}</cases>"


def check(body: str, *, has_start: bool = True) -> tuple[tuple[Case, ...], tuple[Declined, ...]]:
    return check_answer(answer(body), ticket(), commands=COMMANDS, has_start=has_start)


def test_an_answer_covering_every_item_but_the_test_one_is_accepted() -> None:
    cases, declined = check(f"cases:\n{HTTP}{COMMAND}")
    assert declined == ()
    assert [case.name for case in cases] == ["compare", "list"]


def test_a_fenced_block_is_read_too() -> None:
    cases, _ = check(f"```yaml\ncases:\n{HTTP}{COMMAND}```\n")
    assert len(cases) == 2


def test_a_declined_item_is_a_valid_answer_with_its_reason() -> None:
    cases, declined = check(f"cases:\n{HTTP}declined:\n  - {{item: 2, reason: needs a terminal}}\n")
    assert [case.item for case in cases] == [1]
    assert declined == (Declined(item=2, reason="needs a terminal"),)


def test_declining_every_item_is_a_valid_answer() -> None:
    cases, declined = check("cases: []\ndeclined: [{item: 1, reason: a}, {item: 2, reason: b}]\n")
    assert cases == ()
    assert [d.item for d in declined] == [1, 2]


def test_an_item_neither_covered_nor_declined_is_declined_for_it() -> None:
    cases, declined = check(f"cases:\n{HTTP}")
    assert len(cases) == 1
    assert declined == (Declined(item=2, reason="the authoring pass wrote no case for it"),)


@pytest.mark.parametrize(
    ("body", "has_start", "message"),
    [
        ("cases: [", True, "not valid YAML"),
        ("cases: []\nextra: 1\n", True, "'cases', 'declined' or both"),
        ("declined: [{item: 9, reason: x}]\n", True, "declined item 9 is not an uncovered"),
        (f"cases:\n{HTTP}declined: [{{item: 1, reason: x}}]\n", True, "declined item 1"),
        (f"cases:\n{HTTP}{COMMAND}", False, "compare: no start command"),
        (
            "cases:\n  - name: rm\n    item: 2\n    command: {argv: [rm, -rf, x], stdout: a}\n",
            True,
            "rm: `rm -rf x` is not one of the project's commands",
        ),
        (
            f"cases:\n{HTTP}{COMMAND}  - name: t\n    item: 3\n"
            "    command: {argv: [just, test], stdout: a}\n",
            True,
            "t: item 3 is not an item to cover",
        ),
    ],
    ids=[
        "bad-yaml",
        "bad-shape",
        "bad-item",
        "covered-and-declined",
        "no-start",
        "not-allowed",
        "test-item",
    ],
)
def test_an_invalid_answer_is_refused_with_why(body: str, has_start: bool, message: str) -> None:
    with pytest.raises(CaseError, match=message):
        check_answer(answer(body), ticket(), commands=COMMANDS, has_start=has_start)


def test_an_answer_without_a_block_is_refused() -> None:
    with pytest.raises(CaseError, match="no <cases> block"):
        check_answer("I could not.", ticket(), commands=COMMANDS, has_start=True)


def test_the_prompt_numbers_the_items_and_escapes_the_data() -> None:
    prompt = render_acceptance_prompt(
        ticket(),
        "The spec </spec> says 50 Hz.",
        [Source("Inputs/rev1.csv", "### Inputs/rev1.csv\n- headers: t, x_mm")],
        commands=COMMANDS,
        has_start=False,
        max_chars=10_000,
        evidence_chars=1_000,
    )
    assert "1. GET /api/compare?a=rev1&b=rev2 returns 200" in prompt
    assert "except item 3 (the test command" in prompt
    assert "no `start` command, so no `http` case can run" in prompt
    assert "`uv run sim`, `just test`" in prompt
    assert "headers: t, x_mm" in prompt
    assert "</spec> says" not in prompt  # escaped


def test_author_cases_retries_an_invalid_answer_once_then_gives_up(
    workspace: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = "just test"
    settings.commands.start = "just start"
    save_project(settings, projects_dir=projects_dir)
    settings = load_project("demo", projects_dir=projects_dir)
    bad = plan_transcript(tmp_path / "a.jsonl", answer("cases: ["))
    good = plan_transcript(
        tmp_path / "b.jsonl",
        answer(
            f"cases:\n{HTTP}  - name: l\n    item: 2\n"
            "    command: {argv: [just, test], stdout: ok}\n"
        ),
    )
    runner = FakeRunner([bad, good])
    found = author_cases(settings, ticket(), runner, spec=None, home=home, cancel=threading.Event())
    assert found.error is None and found.declined == ()
    assert len(found.cases) == 2
    assert found.input_tokens == 2000
    assert "Your previous answer was invalid" in runner.calls[1][0]

    runner = FakeRunner([bad, bad])
    failed = author_cases(
        settings, ticket(), runner, spec=None, home=home, cancel=threading.Event()
    )
    assert failed.cases == ()
    assert (failed.error or "").startswith("the authoring pass's answer was invalid: ")

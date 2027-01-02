"""The authoring pass: its prompt, how its answer is checked, and the retry."""

import threading
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import Case, CaseError, Declined, parse_case_file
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
ITEMS = "items:\n  - {item: 1, assertions: [both]}\n  - {item: 2, assertions: [mass]}\n"
HTTP = (
    "  - name: compare\n    item: 1\n    asserts: [1]\n"
    "    http: {method: GET, path: /api/compare?a=rev1&b=rev2,"
    " status: 200, json: {a: {revision: rev1}}}\n"
)
COMMAND = (
    "  - name: list\n    item: 2\n    asserts: [1]\n"
    "    command: {argv: [uv, run, sim, list], stdout: 2.5 kg}\n"
)
COMMANDS = ["uv run sim", "just test"]


CLEAN_START = (
    "Every case starts with the app freshly started and its data directory empty. Only what "
    "the app itself sets up at its start is there. Nothing that another case did is visible"
)


def ticket() -> Ticket:
    return parse_ticket(TICKET, "T03-compare.md")


def answer(body: str) -> str:
    """``body`` in its block, with the items' assertions unless it brings its own."""
    body = body if "items:" in body else ITEMS + body
    return f"Here they are.\n<cases>\n{body}</cases>"


def check(body: str, *, has_start: bool = True) -> tuple[tuple[Case, ...], tuple[Declined, ...]]:
    return check_answer(answer(body), ticket(), commands=COMMANDS, has_start=has_start)[:2]


def test_an_answer_covering_every_item_but_the_test_one_is_accepted() -> None:
    cases, declined = check(f"cases:\n{HTTP}{COMMAND}")
    assert declined == ()
    assert [case.name for case in cases] == ["compare", "list"]


def test_a_fenced_block_is_read_too() -> None:
    cases, _ = check(f"```yaml\n{ITEMS}cases:\n{HTTP}{COMMAND}```\n")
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
        ("cases: []\nextra: 1\n", True, "only 'items', 'cases' and 'declined'"),
        ("declined: [{item: 9, reason: x}]\n", True, "declined item 9 is not an uncovered"),
        (f"cases:\n{HTTP}declined: [{{item: 1, reason: x}}]\n", True, "declined item 1"),
        (f"cases:\n{HTTP}{COMMAND}", False, "compare: no start command"),
        (
            "cases:\n  - name: rm\n    item: 2\n    asserts: [1]\n"
            "    command: {argv: [rm, -rf, x], stdout: a}\n",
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


def test_every_item_with_a_case_needs_its_assertions_and_only_those_items() -> None:
    case = HTTP.replace("    asserts: [1]\n", "")
    with pytest.raises(CaseError, match="compare: item 1 has no assertions under 'items'"):
        check(f"items: []\ncases:\n{case}")
    with pytest.raises(CaseError, match="items: item 3 is not an item to cover"):
        check(f"{ITEMS}  - {{item: 3, assertions: [x]}}\ncases:\n{HTTP}")


def test_the_prompt_explains_assertions_and_names_the_worst_outcome() -> None:
    prompt = render_acceptance_prompt(
        ticket(), None, (), commands=COMMANDS, has_start=True, max_chars=10_000, evidence_chars=0
    )
    assert prompt.index("## First: what each item claims") < prompt.index("## Rules")
    assert "together the assertions say what the item says and nothing more" in prompt
    assert "Partial cover is useful and is not a failure" in prompt
    assert "Don't also list such an item under `declined`" in prompt
    assert "a case claims it without checking it. The last is by far the worst" in prompt
    assert "a test run printing `passed`, proves only that the command succeeded" in prompt


def test_the_prompt_says_that_every_case_starts_clean() -> None:
    prompt = render_acceptance_prompt(
        ticket(), None, (), commands=COMMANDS, has_start=True, max_chars=10_000, evidence_chars=0
    )
    assert CLEAN_START in prompt
    assert "a case creates everything it needs in its own `before` steps" in prompt
    assert "Never rely on the order of the cases" in prompt


def test_gate_asserts_may_name_only_the_projects_gates_and_stand_for_no_case() -> None:
    items = "items:\n  - {item: 1, assertions: [both], gate_asserts: {%s: [1]}}\n"

    def found(body: str) -> tuple[Declined, ...]:
        gates = ("lint", "test")
        return check_answer(answer(body), ticket(), commands=COMMANDS, has_start=True, gates=gates)[
            1
        ]

    # Item 1 is the gate's, so only item 2 is left without anything.
    assert [d.item for d in found(items % "test" + "cases: []\n")] == [2]
    with pytest.raises(CaseError, match="item 1's gate_asserts names 'smoke'.* lint, test"):
        found(items % "smoke" + "cases: []\n")
    # Declined too (no *case* can check it): kept, and never a reason to hold the ticket.
    both = found(items % "test" + "cases: []\ndeclined: [{item: 1, reason: r}]\n")
    assert [d.item for d in both] == [1, 2]


def test_the_prompt_says_what_a_passing_command_proves_and_which_items_are_marked() -> None:
    marked = TICKET.replace("both revisions\n", "both revisions <!-- check: gate:lint -->\n")
    marked = marked.replace(
        "`just test` passes\n", "`just test` passes <!-- check: gate:test -->\n"
    )
    prompt = render_acceptance_prompt(
        parse_ticket(marked, "T03-compare.md"),
        None,
        (),
        commands=COMMANDS,
        has_start=True,
        max_chars=10_000,
        evidence_chars=0,
        gates={"lint": "just lint", "test": "just test", "secret_scan": None},
    )
    assert "`lint` (runs `just lint`); `test` (runs `just test`); `secret_scan`." in prompt
    assert "A command exiting zero proves that the command exited zero, and nothing more" in prompt
    assert "never a claim about a file's contents or a rendered page" in prompt
    assert "A mark says where the plan expected the proof, not that the gate gives it" in prompt
    assert "both revisions (marked as checked by the `lint` gate)\n" in prompt
    assert "3. `just test` passes\n" in prompt


def test_the_prompts_own_example_answer_is_valid() -> None:
    prompt = render_acceptance_prompt(
        ticket(), None, (), commands=COMMANDS, has_start=True, max_chars=10_000, evidence_chars=0
    )
    body = prompt.split("<cases>\n")[-1].split("</cases>")[0]
    found = parse_case_file(f"ticket: T03\n{body}", "T03")
    assert [(case.item, case.asserts) for case in found.cases] == [(1, [1, 2]), (3, [1]), (2, [1])]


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
            f"cases:\n{HTTP}  - name: l\n    item: 2\n    asserts: [1]\n"
            "    command: {argv: [just, test], stdout: ok}\n"
        ),
    )
    runner = FakeRunner([bad, good])
    found = author_cases(settings, ticket(), runner, spec=None, home=home, cancel=threading.Event())
    assert found.error is None and found.declined == ()
    assert len(found.cases) == 2
    assert found.input_tokens == 2000
    assert [entry.item for entry in found.items] == [1, 2]
    assert "Your previous answer was invalid" in runner.calls[1][0]

    runner = FakeRunner([bad, bad])
    failed = author_cases(
        settings, ticket(), runner, spec=None, home=home, cancel=threading.Event()
    )
    assert failed.cases == ()
    assert (failed.error or "").startswith("the authoring pass's answer was invalid: ")


def test_an_answer_keeps_its_emoji_and_accents() -> None:
    cases, _ = check(f"cases:\n{COMMAND.replace('2.5 kg', 'café 🎉')}")
    assert [case.command.stdout for case in cases if case.command] == ["café 🎉"]


def test_a_broken_character_is_an_invalid_answer_not_a_crash() -> None:
    with pytest.raises(CaseError, match="half a surrogate pair"):
        check("cases:\n" + COMMAND.replace("2.5 kg", r'"\ud83c"'))

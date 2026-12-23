"""``case_refusal``, the one set of rules for a case (T94), and the second authoring answer,
which drops a refused case instead of failing."""

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import CaseError, parse_case_file
from spoolhq.services.planner import author_cases, case_refusal, check_answer
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.tickets import Ticket, parse_ticket
from tests.conftest import plan_transcript

TICKET = """\
---
id: T05
title: Items
phase: 1
depends_on: []
status: ready
estimate_h: 2
needs_examples: ''
---

## Interface
- `GET /api/items → 200 [{id, name}]`
- `uv run app seed <file>` → seeds

## Done when
- [ ] /api/x/15 is served by name
- [ ] The items are listed
- [ ] `just test` passes
"""
READ_ID = {"path": "/api/items/{{step1.id}}", "before": [{"method": "GET", "path": "/api/items"}]}
SELECT = {
    "path": "/api/items/{{a}}",
    "before": [
        {
            "method": "GET",
            "path": "/api/items",
            "select": {"where": {"name": "a"}, "field": "id", "as": "a"},
        }
    ],
}
OPEN = {"status": "Open"}


def ticket() -> Ticket:
    return parse_ticket(TICKET, "T05-items.md")


def http(path: str = "/api/x/15", **fields: Any) -> dict[str, Any]:
    return {"http": {"method": "GET", "path": path, "status": 200, **fields}}


def refusal(kind: dict[str, Any], has_start: bool = True) -> Any:
    body = {"ticket": "T05", "cases": [{"name": "c", "item": 1, **kind}]}
    [case] = parse_case_file(json.dumps(body), "T05").cases
    return case_refusal(case, ticket(), commands=["just test"], has_start=has_start)


@pytest.mark.parametrize(
    "kind",
    [
        http(json={"name": "a"}),
        http(**SELECT),
        http(json=[]),
        http(json={"rows": []}),
        http(),
        http(json=[OPEN, OPEN]),
        http("//["),  # a path urlsplit can't read
        {"command": {"argv": ["just", "test", "-k", "x"], "stdout": "ok"}},
    ],
)
def test_a_case_no_rule_refuses(kind: dict[str, Any]) -> None:
    assert refusal(kind) is None


@pytest.mark.parametrize(
    ("kind", "has_start", "impossible", "reason"),
    [
        (http("/api/x/16", json={"name": "a"}), True, False, "the id 16 in its path"),
        (http(), False, True, "no start command"),
        (http("/api/x/16"), False, True, "no start command"),  # the impossible rule wins
        (http(**READ_ID), True, True, "declares returns a list"),
        (http(**{**READ_ID, "json": {"id": 4}}), True, True, "declares returns a list"),
        (http(json={}), True, False, "its json expects {}, which matches any object"),
        (http(json=[{}]), True, False, "expects {}"),
        (http(json={"errors": {}}), True, False, "expects {}"),
        (http(json=[OPEN] * 4), True, False, "a list of 4 items"),
        ({"command": {"argv": ["python", "-c", "x"], "stdout": "x"}}, True, True, "is not one of"),
        ({"command": {"argv": ["uv", "run", "x"], "stdout": "x"}}, True, True, "a placeholder"),
    ],
)
def test_a_refused_case_says_why_and_whether_it_can_ever_pass(
    kind: dict[str, Any], has_start: bool, impossible: bool, reason: str
) -> None:
    found = refusal(kind, has_start)
    assert found is not None
    assert found.impossible is impossible
    assert reason in found.reason


BAD = "{name: bad, item: 1, asserts: [1], http: {method: GET, path: /api/x/16, status: 200}}"
GOOD = "{name: good, item: 2, asserts: [1], command: {argv: [just, test], stdout: ok}}"
ITEMS = "items: [{item: 1, assertions: [a]}, {item: 2, assertions: [b]}]"


def answer(*cases: str, items: str = ITEMS) -> str:
    return f"<cases>\n{items}\ncases: [{', '.join(cases)}]\n</cases>"


def check(text: str, *, drop: bool) -> Any:
    return check_answer(
        text, ticket(), commands=["just test"], has_start=True, gates=["test"], drop_refused=drop
    )


def test_the_first_answer_names_every_rule_a_case_breaks() -> None:
    both = BAD.replace("status: 200", "status: 200, json: {}")
    with pytest.raises(CaseError) as caught:
        check(answer(both, GOOD), drop=False)
    assert str(caught.value) == (
        "bad: the id 16 in its path is not fixed by the ticket; take it from an earlier step"
        " with {{stepN.id}} or a `select`, or decline the item; bad: its json expects {},"
        " which matches any object; name at least one field"
    )


def test_a_dropped_case_leaves_its_item_to_what_else_proves_it() -> None:
    another = GOOD.replace("good", "more").replace("item: 2", "item: 1")
    cases, declined, _ = check(answer(BAD, another, GOOD), drop=True)
    assert [c.name for c in cases] == ["more", "good"] and declined == ()

    by_gate = ITEMS.replace("[a]", "[a], gate_asserts: {test: [1]}")
    cases, declined, _ = check(answer(BAD, GOOD, items=by_gate), drop=True)
    assert [c.name for c in cases] == ["good"] and declined == ()


def test_a_dropped_cases_long_reason_fits_the_declined_item() -> None:
    argv = json.dumps(["x" * 1_900, "y" * 1_900])
    long = f"{{name: l, item: 1, asserts: [1], command: {{argv: {argv}, stdout: x}}}}"
    _, declined, _ = check(answer(long, GOOD), drop=True)
    assert len(declined[0].reason) == 2_000


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            answer(BAD, items=ITEMS.replace("item: 2", "item: 9")),
            "item 9 is not an item to cover",
        ),
        ("<cases>\ncases: [\n</cases>", "not valid YAML"),
    ],
    ids=["item", "yaml"],
)
def test_any_other_problem_still_fails_the_second_answer(text: str, problem: str) -> None:
    with pytest.raises(CaseError, match=problem):
        check(text, drop=True)


def test_one_refused_case_in_both_answers_no_longer_holds_the_ticket(
    workspace: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test, settings.commands.start = "just test", "just start"
    save_project(settings, projects_dir=projects_dir)
    same = [plan_transcript(tmp_path / f"{n}.jsonl", answer(BAD, GOOD)) for n in "ab"]
    runner = FakeRunner(same)
    settings = load_project("demo", projects_dir=projects_dir)
    found = author_cases(settings, ticket(), runner, spec=None, home=home, cancel=threading.Event())
    assert found.error is None
    assert "bad: the id 16 in its path is not fixed by the ticket" in runner.calls[1][0]
    assert "Never write an empty object `{}`" in runner.calls[0][0]
    assert [c.name for c in found.cases] == ["good"]
    [declined] = found.declined
    assert declined.item == 1 and "the id 16 in its path" in declined.reason

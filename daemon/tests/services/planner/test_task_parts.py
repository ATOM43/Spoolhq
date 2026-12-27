"""The task's numbered parts and the plan's coverage of them (T134)."""

import time
from typing import Any

import pytest

from spoolhq.services.planner.task_parts import MAX_PARTS, Part, check_coverage, split_task

TASK = """\
# Loans

A small app for a library.
It has two pages.

## Pages
- List the loans
  with their due dates

  A late one is red.
- Filter them by:
  - reader
  - state
1. Import `data/`

   ```sh
   - not an item
   ```
2) Export them

```text
- not a part

nor this
```

    indented code

Setext heading
---
* * *
| a | b |
|---|---|
| 1 | 2 |
~~~
open to the end
"""
PARTS = [
    "A small app for a library.\nIt has two pages.",
    "List the loans\n  with their due dates\n  A late one is red.",
    "Filter them by:\n  - reader\n  - state",
    "Import `data/`\n   ```sh\n   - not an item\n   ```",
    "Export them",
    "| a | b |\n|---|---|\n| 1 | 2 |",
]


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_list_items_and_paragraphs_are_the_parts(newline: str) -> None:
    parts = split_task(TASK.replace("\n", newline))
    assert [part.text for part in parts] == PARTS
    assert [part.id for part in parts] == ["S1", "S2", "S3", "S4", "S5", "S6"]


@pytest.mark.parametrize("task", ["", "# Only a heading\n", "---\n\n***\n", "```\ncode\n```\n"])
def test_a_task_without_text_has_no_parts(task: str) -> None:
    assert split_task(task) == ()


def test_neighbours_under_one_heading_are_joined_above_the_limit() -> None:
    lines = [f"- a{n}" for n in range(3)] + ["# B"] + [f"- b{n}" for n in range(257)]
    parts = split_task("\n".join(lines))
    assert len(parts) == MAX_PARTS == 200
    assert "\n".join(part.text for part in parts).split() == [
        line[2:] for line in lines if line != "# B"
    ]
    assert not any("a" in part.text and "b" in part.text for part in parts)
    assert len(split_task("\n".join(f"- {n}" for n in range(1000)))) == 200
    # Nothing to join: every part has a heading of its own.
    assert len(split_task("\n".join(f"# h\n- {n}" for n in range(260)))) == 260


def test_a_huge_task_is_split_at_once() -> None:
    start = time.perf_counter()
    split_task("- a\n" * 100_000)
    split_task("- " * 500_000 + "x")
    split_task("`" * 1_000_000)
    assert time.perf_counter() - start < 5


TEST = "`just test` passes"
ITEMS = {"T01": ["one", "two", TEST], "T05": ["kept"]}
TWO = (Part("S1", "Build it"), Part("S2", "Publish it"))
FINE = {"part": "S1", "items": ["T01.2", "T05.1"]}


def check(*second: Any) -> tuple[list[str], list[str]]:
    notes, left = check_coverage([FINE, *second], TWO, ITEMS, TEST)
    assert {note.code for note in notes} <= {"uncovered_part"}
    return [note.message for note in notes], [part.part for part in left]


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"part": "S2", "items": ["T09.1"]}, "S2 names T09.1, but there is no ticket T09"),
        ({"part": "S2", "items": ["T01.4"]}, "S2 names T01.4, but T01 has 3 items"),
        ({"part": "S2", "items": ["T01.0"]}, "S2 names T01.0, but T01 has 3 items"),
        (
            {"part": "S2", "items": ["T01.1", "T01.3"]},
            "S2 names T01.3, the test command, which proves no part",
        ),
        (
            {"part": "S2", "items": ["T01"]},
            "S2 names T01, which isn't a ticket and an item's number",
        ),
        ({"part": "S2", "items": [7]}, "S2 names 7, which isn't a ticket and an item's number"),
        ({"part": "S2", "items": "T01.1"}, "S2 has items that aren't a list"),
        ({"part": "S2", "items": []}, "S2 has no item and no reason"),
        ({"part": "S2", "items": [], "why": "later"}, "S2 has no item and no reason"),
        ({"part": "S2", "items": [], "why": ["person"]}, "S2 has no item and no reason"),
        ({"part": "S2", "items": [], "why": "person"}, 'S2 is "person" without a note'),
        ({"part": "S2", "why": "person", "note": " \n"}, 'S2 is "person" without a note'),
        ({"part": "S2", "why": "out_of_scope"}, 'S2 is "out_of_scope" without a note'),
    ],
)
def test_an_entry_that_is_wrong(entry: dict[str, Any], message: str) -> None:
    assert check(entry) == ([message], [])


def test_every_part_has_exactly_one_entry() -> None:
    context = {"part": "S2", "items": [], "why": "context"}
    assert check(context) == ([], [])
    assert check() == (["S2 isn't in coverage"], [])
    assert check(context, context) == (["S2 has 2 entries in coverage"], [])
    assert check(context, {"part": "S3"}, "x") == (
        ["coverage names S3, which is no part", "coverage names None, which is no part"],
        [],
    )


def test_what_only_a_person_can_do_is_listed_with_the_note() -> None:
    entry = {"part": "S2", "items": [], "why": "person", "note": "Needs\nan account\x1b[0m"}
    notes, [part] = check_coverage([FINE, entry], TWO, ITEMS, TEST)
    assert notes == []
    assert (part.text, part.why, part.note) == ("Publish it", "person", "Needs an account[0m")


@pytest.mark.parametrize("raw", [None, "x", {"S1": []}])
def test_no_coverage_is_one_question_that_stands_for_every_part(raw: Any) -> None:
    [note], _ = check_coverage(raw, TWO, ITEMS, TEST)
    assert (note.message, note.count) == ("the plan's coverage of the task's 2 parts is missing", 2)
    assert check_coverage(raw, (), ITEMS, TEST) == ([], [])

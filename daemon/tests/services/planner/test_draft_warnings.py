"""``small_tickets``: many small tickets cost more than a few large ones."""

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from spoolhq.services.planner import PLAN_FILE, draft_warnings
from spoolhq.services.projects import Commands
from spoolhq.services.tickets import Ticket, parse_ticket


def drafts(hours: Sequence[float], status: str = "draft") -> list[Ticket]:
    return [
        parse_ticket(
            f"---\nid: T{n:02d}\ntitle: One\nphase: 0\nstatus: {status}\nestimate_h: {h}\n---\n",
            f"T{n:02d}-one.md",
        )
        for n, h in enumerate(hours, 1)
    ]


@pytest.mark.parametrize(
    ("hours", "setup", "start"),
    [
        ([2.5] * 9 + [3] * 5, None, "14 tickets, 2.7 h on average. Fewer, larger tickets cost"),
        ([6] * 4, None, None),
        ([4] * 4, None, None),
        ([1] * 3, None, None),
        ([1] * 4, None, "4 tickets, 1 h on average"),
        ([1] * 4, "T01", None),
        ([1] + [4] * 4, "T01", None),
    ],
)
def test_many_small_tickets(
    tmp_path: Path, hours: list[float], setup: str | None, start: str | None
) -> None:
    found = draft_warnings(drafts(hours), tmp_path, setup, Commands())
    assert [(w.code, w.ticket_ids) for w in found] == ([("small_tickets", ())] if start else [])
    assert all(w.message.startswith(start or "") for w in found)
    assert draft_warnings(drafts(hours, "ready"), tmp_path, setup, Commands()) == []


@pytest.mark.parametrize(
    ("lines", "setup", "start"),
    [
        ([150] * 4, None, "4 tickets, 150 changed lines on average. Fewer, larger tickets cost"),
        ([150] * 2, None, None),
        ([200] * 4, None, None),
        ([199] * 4, None, "4 tickets, 199 changed lines"),
        ([5, 200, 200, 200, 200], "T01", None),
        ([150] * 4, "T01", None),
        # Without a number for each ticket the hours count.
        ([150] * 3 + [None], None, "4 tickets, 1 h on average"),
        ("x", None, "4 tickets, 1 h on average"),
    ],
)
def test_the_expected_lines_count_instead_of_the_hours(
    tmp_path: Path, lines: list[int | None] | str, setup: str | None, start: str | None
) -> None:
    sizes = lines if isinstance(lines, str) else {f"T{n:02d}": x for n, x in enumerate(lines, 1)}
    (tmp_path / PLAN_FILE).parent.mkdir()
    (tmp_path / PLAN_FILE).write_text(json.dumps({"expected_lines": sizes}), encoding="utf-8")
    found = draft_warnings(
        drafts([1] * (4 if lines == "x" else len(lines))), tmp_path, setup, Commands()
    )
    assert [w.code for w in found] == (["small_tickets"] if start else [])
    assert all(w.message.startswith(start or "") for w in found)

"""``small_tickets``: many small tickets cost more than a few large ones."""

import json
from pathlib import Path

import pytest

from spoolhq.services.planner import PLAN_FILE, draft_warnings
from spoolhq.services.projects import Commands
from spoolhq.services.tickets import Ticket, parse_ticket


def drafts(count: int, status: str = "draft") -> list[Ticket]:
    return [
        parse_ticket(
            f"---\nid: T{n:02d}\ntitle: One\nphase: 0\nstatus: {status}\nestimate_h: 1\n---\n",
            f"T{n:02d}-one.md",
        )
        for n in range(1, count + 1)
    ]


@pytest.mark.parametrize(
    ("lines", "limit", "setup", "start"),
    [
        ([600] * 4, 2500, None, "4 tickets, 600 changed lines on average. Fewer, larger tickets"),
        ([300, 900, 500, 700], 2500, None, "4 tickets, 600 changed lines on average."),
        ([625] * 4, 2500, None, None),
        ([600] * 3, 2500, None, None),
        ([200] * 4, 800, None, None),
        ([199] * 4, 800, None, "4 tickets, 199 changed lines"),
        ([5, 625, 625, 625, 625], 2500, "T01", None),
        ([600] * 4, 2500, "T01", None),
        # Without a number for each ticket nothing is said, however few the hours.
        ([150] * 3 + [None], 2500, None, None),
        ("x", 2500, None, None),
        (None, 2500, None, None),
    ],
)
def test_many_small_tickets(
    tmp_path: Path,
    lines: list[int | None] | str | None,
    limit: int,
    setup: str | None,
    start: str | None,
) -> None:
    if lines is not None:
        sizes = lines if lines == "x" else {f"T{n:02d}": x for n, x in enumerate(lines, 1)}
        (tmp_path / PLAN_FILE).parent.mkdir()
        (tmp_path / PLAN_FILE).write_text(json.dumps({"expected_lines": sizes}), encoding="utf-8")
    count = len(lines) if isinstance(lines, list) else 4
    found = draft_warnings(drafts(count), tmp_path, setup, Commands(), limit)
    assert [(w.code, w.ticket_ids) for w in found] == ([("small_tickets", ())] if start else [])
    assert all(w.message.startswith(start or "") for w in found)
    assert draft_warnings(drafts(count, "ready"), tmp_path, setup, Commands(), limit) == []

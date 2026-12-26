"""``small_tickets``: many small tickets cost more than a few large ones."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from spoolhq.services.planner import draft_warnings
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

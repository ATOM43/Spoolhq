"""``allow_deletions``: anchored globs only, a warning for one matching nothing, and no
trace in a file that doesn't use it."""

from pathlib import Path

import pytest

from spoolhq.services.tickets import (
    TicketValidationError,
    load_ticket,
    parse_ticket,
    save_ticket,
    unmatched_globs,
)

HEAD = "---\nid: T01\ntitle: Remove items\nphase: 0\nstatus: ready\nestimate_h: 2\n"
BODY = "---\n\n## Done when\n\n- [ ] gone\n"


def text(globs: str | None) -> str:
    return HEAD + (f"allow_deletions: {globs}\n" if globs is not None else "") + BODY


@pytest.mark.parametrize(
    ("globs", "message"),
    [
        ('["*"]', "'*' has no directory"),
        ('["**"]', "'**' has no directory"),
        ('["*.py"]', "'*.py' has no directory"),
        ('["test_*.py"]', "'test_*.py' has no directory"),
        ('["**/tests/test_x.py"]', "must start with a directory name, not a wildcard"),
        ('["/abs/tests/x.py"]', "must be a relative path"),
        ('["backend/../x.py"]', "must be a relative path"),
    ],
)
def test_over_broad_globs_are_errors_on_the_field(globs: str, message: str) -> None:
    with pytest.raises(TicketValidationError) as caught:
        parse_ticket(text(globs), "T01-x.md")
    [error] = caught.value.errors
    assert error.startswith("tickets/T01-x.md: allow_deletions: ")
    assert message in error


def test_anchored_globs_are_accepted() -> None:
    globs = '["backend/tests/test_items*.py", "backend/tests/items/**"]'
    ticket = parse_ticket(text(globs), "T01-x.md")
    assert ticket.meta.allow_deletions == ["backend/tests/test_items*.py", "backend/tests/items/**"]


def test_a_glob_matching_nothing_is_only_a_warning() -> None:
    files = ["backend/tests/test_items.py", "README.md"]
    globs = ["backend/tests/test_items*.py", "backend/tests/gone/**"]
    assert unmatched_globs(globs, files) == [
        "allow_deletions: 'backend/tests/gone/**' matches no file in the repo yet"
    ]


def test_a_ticket_without_the_field_round_trips_byte_identically(projects_dir: Path) -> None:
    tickets = projects_dir / "demo" / "tickets"
    tickets.mkdir(parents=True)
    path = tickets / "T01-x.md"
    path.write_bytes(text(None).encode())
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    assert ticket.meta.allow_deletions == []
    save_ticket("demo", ticket, projects_dir=projects_dir)
    assert path.read_bytes() == text(None).encode()

    ticket.meta.status = "blocked"
    save_ticket("demo", ticket, projects_dir=projects_dir)
    assert path.read_bytes() == text(None).replace("ready", "blocked").encode()

    ticket.meta.allow_deletions = ["backend/tests/test_items*.py"]
    save_ticket("demo", ticket, projects_dir=projects_dir)
    assert "allow_deletions:" in path.read_text(encoding="utf-8")
    reloaded = load_ticket("demo", "T01", projects_dir=projects_dir)
    assert reloaded.meta.allow_deletions == ["backend/tests/test_items*.py"]


@pytest.mark.parametrize(
    "globs",
    [
        '["backend/tests/test_items*.py", "backend/tests/items/**"]',
        "\n  - backend/tests/test_items*.py\n  - 'backend/tests/items/**'  # gone",
    ],
    ids=["flow", "block"],
)
def test_a_ticket_with_the_field_round_trips_byte_identically(
    projects_dir: Path, globs: str
) -> None:
    tickets = projects_dir / "demo" / "tickets"
    tickets.mkdir(parents=True)
    path = tickets / "T01-x.md"
    path.write_bytes(text(globs).encode())
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    assert ticket.meta.allow_deletions == ["backend/tests/test_items*.py", "backend/tests/items/**"]
    save_ticket("demo", ticket, projects_dir=projects_dir)
    assert path.read_bytes() == text(globs).encode()

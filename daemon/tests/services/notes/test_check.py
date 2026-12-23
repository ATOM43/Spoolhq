"""The notes check: the DECISIONS.md index against the area files."""

from pathlib import Path

import pytest

from spoolhq.services.notes import ROOT, notes_problems

GOOD_INDEX = (
    "# Decisions\n\n001 · One · docs/decisions/general.md\n002 · Two · docs/decisions/api.md\n"
)


def layout(repo: Path, index: str, general: str, api: str = "002. Two\n    Why.\n") -> None:
    (repo / "docs/decisions").mkdir(parents=True)
    (repo / "DECISIONS.md").write_text(index, encoding="utf-8")
    (repo / "docs/decisions/general.md").write_text(general, encoding="utf-8")
    (repo / "docs/decisions/api.md").write_text(api, encoding="utf-8")


def test_a_matching_index_passes(tmp_path: Path) -> None:
    layout(tmp_path, GOOD_INDEX, "# General\n\n001. One\n    Text.\n    12. not an entry\n")
    assert notes_problems(tmp_path, ROOT) == []


def test_bold_headings_match_their_index_titles(tmp_path: Path) -> None:
    layout(tmp_path, GOOD_INDEX, "1. **One** and the reason.\n", "2. **Two**\n")
    assert notes_problems(tmp_path, ROOT) == []


@pytest.mark.parametrize("decisions", [None, "# Decisions\n", "# Decisions\n\n1. Flat entry.\n"])
def test_no_index_has_nothing_to_match(tmp_path: Path, decisions: str | None) -> None:
    if decisions is not None:
        (tmp_path / "DECISIONS.md").write_text(decisions, encoding="utf-8")
    assert notes_problems(tmp_path, ROOT) == []


def test_a_missing_number_is_caught(tmp_path: Path) -> None:
    index = GOOD_INDEX.replace("002 ·", "003 ·")
    layout(tmp_path, index, "001. One\n", "003. Two\n")
    assert notes_problems(tmp_path, ROOT) == ["DECISIONS.md: 2 is missing"]


def test_a_duplicate_is_caught(tmp_path: Path) -> None:
    layout(tmp_path, GOOD_INDEX, "001. One\n002. Two\n")
    assert notes_problems(tmp_path, ROOT) == ["docs/decisions: 2 has 2 entries"]
    (tmp_path / "DECISIONS.md").write_text(GOOD_INDEX + GOOD_INDEX, encoding="utf-8")
    assert notes_problems(tmp_path, ROOT)[0] == "DECISIONS.md: 1 is listed 2 times"


def test_a_title_mismatch_is_caught(tmp_path: Path) -> None:
    layout(tmp_path, GOOD_INDEX, "001. Uno\n")
    assert notes_problems(tmp_path, ROOT) == ["DECISIONS.md: 1 title 'One' != heading 'Uno'"]


def test_entries_and_index_lines_without_a_partner_are_caught(tmp_path: Path) -> None:
    layout(tmp_path, GOOD_INDEX, "001. One\n009. Stray\n", "")
    assert notes_problems(tmp_path, ROOT) == [
        "docs/decisions/general.md: 9 is not in DECISIONS.md",
        "DECISIONS.md: 2 has no entry in docs/decisions/",
    ]


def test_an_entry_in_another_area_file_is_caught(tmp_path: Path) -> None:
    layout(tmp_path, GOOD_INDEX, "001. One\n002. Two\n", "")
    assert notes_problems(tmp_path, ROOT) == [
        "DECISIONS.md: 2 points to docs/decisions/api.md, but it is in docs/decisions/general.md"
    ]


START, END = "<!-- spoolhq:recent:start -->", "<!-- spoolhq:recent:end -->"


def progress(repo: Path, *tickets: int, words: int = 5, files: bool = True) -> None:
    """PROGRESS.md with one entry per ticket, newest first, and their full-note files."""
    body = "\n".join(f"### T{n:02d} · Part {n} (2026-12-01)\n\n{'w ' * words}\n" for n in tickets)
    (repo / "PROGRESS.md").write_text(f"# Progress\n\n{START}\n\n{body}\n{END}\n", "utf-8")
    if files:
        (repo / "docs/progress").mkdir(parents=True, exist_ok=True)
        for n in tickets:
            (repo / f"docs/progress/T{n:02d}.md").write_text("Full.\n", encoding="utf-8")


def test_five_entries_with_their_files_pass_and_an_archive_is_ignored(tmp_path: Path) -> None:
    progress(tmp_path, 5, 4, 3, 2, 1, words=80)
    (tmp_path / "docs/progress-archive.md").write_text("### T00 · way too long\n" * 99)
    assert notes_problems(tmp_path, ROOT) == []


def test_a_sixth_entry_fails_naming_the_oldest(tmp_path: Path) -> None:
    progress(tmp_path, 6, 5, 4, 3, 2, 1)
    assert notes_problems(tmp_path, ROOT) == [
        "PROGRESS.md has 6 entries, at most 5; the oldest is '### T01 · Part 1 (2026-12-01)'"
    ]


def test_an_entry_over_80_words_fails_naming_it(tmp_path: Path) -> None:
    progress(tmp_path, 2, words=81)
    assert notes_problems(tmp_path, ROOT) == [
        "PROGRESS.md: '### T02 · Part 2 (2026-12-01)' has 81 words, at most 80"
    ]


def test_an_entry_without_its_progress_file_fails_naming_it(tmp_path: Path) -> None:
    progress(tmp_path, 3, 2)
    (tmp_path / "docs/progress/T02.md").unlink()
    assert notes_problems(tmp_path, ROOT) == [
        "PROGRESS.md: '### T02 · Part 2 (2026-12-01)' has no docs/progress/T02.md"
    ]


def test_an_entry_naming_no_ticket_fails(tmp_path: Path) -> None:
    text = f"{START}\n### Hand written\n\nHi.\n{END}\n"
    (tmp_path / "PROGRESS.md").write_text(text, encoding="utf-8")
    assert notes_problems(tmp_path, ROOT) == ["PROGRESS.md: '### Hand written' names no ticket"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# Progress\n\n## T01\n\nOld, flat, no markers.\n", []),
        (
            f"{END}\n{START}\n",
            ["PROGRESS.md needs exactly one spoolhq:recent start and end marker"],
        ),
    ],
)
def test_markers_decide_what_is_checked(tmp_path: Path, text: str, expected: list[str]) -> None:
    (tmp_path / "PROGRESS.md").write_text(text, encoding="utf-8")
    assert notes_problems(tmp_path, ROOT) == expected

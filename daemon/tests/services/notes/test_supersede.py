"""Marking a decision that a merged ticket replaced (T126)."""

from pathlib import Path

import pytest

from spoolhq.services.context import read_repo_docs
from spoolhq.services.notes import (
    OWN,
    ROOT,
    FolderFiles,
    NotesHome,
    mark_superseded,
    notes_problems,
    recorded_decisions,
)

TITLE = "Drop the page · **now**\n\nand more"


def write(repo: Path, home: NotesHome, index: bytes, ui: bytes) -> tuple[Path, Path]:
    area = repo / home.decisions_dir / "ui.md"
    area.parent.mkdir(parents=True)
    area.write_bytes(ui)
    (repo / home.decisions).write_bytes(index)
    return repo / home.decisions, area


@pytest.mark.parametrize("home", [ROOT, OWN])
@pytest.mark.parametrize("eol", [b"\n", b"\r\n"])
def test_the_entry_and_the_index_get_the_same_mark_and_the_rest_keeps_its_bytes(
    tmp_path: Path, home: NotesHome, eol: bytes
) -> None:
    area = f"{home.decisions_dir}/ui.md".encode()
    index = b"# Decisions\n\n001 \xc2\xb7 Keep /items \xc2\xb7 %s\n002 \xc2\xb7 Bold \xc2\xb7 %s\n"
    ui = b"# UI \xff\n\n001. Keep /items\n    People link to it.\n\n002. **Bold** and text.\n\nEnd"
    files = write(
        tmp_path, home, (index % (area, area)).replace(b"\n", eol), ui.replace(b"\n", eol)
    )
    assert recorded_decisions(FolderFiles(tmp_path), home) == {1: area.decode(), 2: area.decode()}

    changed = mark_superseded(tmp_path, home, [2, 1, 1, 99], "T14", TITLE)

    assert changed == sorted([area.decode(), home.decisions])
    after = [path.read_bytes().replace(eol, b"\n") for path in files]
    mark = b" (superseded by T14)"
    note = b"    Superseded by T14: Drop the page - **now** and more\n"
    assert after[0] == (
        b"# Decisions\n\n001 \xc2\xb7 Keep /items%s \xc2\xb7 %s\n002 \xc2\xb7 Bold%s \xc2\xb7 %s\n"
        % (mark, area, mark, area)
    )
    assert after[1] == (
        b"# UI \xff\n\n001. Keep /items%s\n    People link to it.\n%s"
        b"\n002. **Bold%s** and text.\n%s\nEnd" % (mark, note, mark, note)
    )
    assert notes_problems(tmp_path, home) == []
    shown = read_repo_docs(tmp_path, 20, home).decisions_md or ""
    assert "Superseded by T14: Drop the page" in shown and "People link to it." in shown

    before = [path.read_bytes() for path in files]
    assert mark_superseded(tmp_path, home, [1, 2], "T15", "Again") == []
    assert [path.read_bytes() for path in files] == before


def test_an_entry_at_the_end_of_a_file_without_a_newline(tmp_path: Path) -> None:
    line = "001 · A · docs/decisions/ui.md".encode()
    _, area = write(tmp_path, ROOT, line, b"001. A\n    Why.")
    mark_superseded(tmp_path, ROOT, [1], "T14", "B")
    assert area.read_bytes() == b"001. A (superseded by T14)\n    Why.\n    Superseded by T14: B\n"
    assert notes_problems(tmp_path, ROOT) == []


@pytest.mark.parametrize("area", ["../ui.md", "docs/decisions/../ui.md", "README.md"])
def test_an_index_line_that_leads_elsewhere_is_no_decision(tmp_path: Path, area: str) -> None:
    index, _ = write(tmp_path, ROOT, f"001 · A · {area}\n".encode(), b"001. A\n")
    before = index.read_bytes()
    assert recorded_decisions(FolderFiles(tmp_path), ROOT) == {}
    assert mark_superseded(tmp_path, ROOT, [1], "T14", "B") == []
    assert index.read_bytes() == before

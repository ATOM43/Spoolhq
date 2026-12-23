"""The fastapi-react template's notes layout, without installing anything."""

from pathlib import Path

from spoolhq.services.notes import END, ROOT, START, FolderFiles, notes_home, notes_problems
from spoolhq.services.templates import open_template, render


def test_a_generated_project_starts_in_the_split_layout(tmp_path: Path) -> None:
    repo = tmp_path / "demo"
    with open_template("fastapi-react") as template:
        render(template, repo, "demo")
    progress = (repo / "PROGRESS.md").read_text(encoding="utf-8")
    assert progress.startswith("# Progress\n\n## What exists\n")
    assert progress.endswith(f"{START}\n{END}\n")
    decisions = (repo / "DECISIONS.md").read_text(encoding="utf-8")
    assert decisions.startswith("# Decisions\n")
    assert (repo / "docs" / "decisions" / ".gitkeep").is_file()
    assert (repo / "docs" / "progress" / ".gitkeep").is_file()
    assert not (repo / "docs" / "progress-archive.md").exists()
    assert "progress-archive" not in progress
    # Nothing to fix before the first ticket.
    assert notes_home(FolderFiles(repo)) == ROOT
    assert notes_problems(repo, ROOT) == []
    claude = (repo / "CLAUDE.md").read_text(encoding="utf-8")
    assert "go in your run note, never into the notes files" in claude
    assert "full progress note goes in `docs/progress/T<NN>.md`" in claude
    assert "summary of at most 80 words is its entry in `PROGRESS.md`" in claude
    assert "Nothing is archived" in claude and "progress-archive" not in claude

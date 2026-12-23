"""Where SpoolHQ keeps its notes: ``notes_home`` on a commit and on a folder."""

from pathlib import Path

import pytest

from spoolhq.services.git import CommitFiles, GitError
from spoolhq.services.notes import (
    END,
    OWN,
    ROOT,
    START,
    Decision,
    FolderFiles,
    NotesError,
    NotesHome,
    RunNote,
    is_notes_path,
    notes_home,
    notes_problems,
    write_notes,
)
from tests.conftest import run_git
from tests.services.notes.test_write import DAY

MARKED = f"# Progress\n\n{START}\n{END}\n"
INDEX = "# Decisions\n\n001 · One · docs/decisions/api.md\n"


def commit(repo: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    run_git(repo, "add", "--all")
    run_git(repo, "commit", "--quiet", "--no-verify", "--allow-empty", "-m", "files")


@pytest.mark.usefixtures("git_identity")
@pytest.mark.parametrize(
    ("files", "home"),
    [
        ({}, ROOT),
        ({"README.md": "x\n", "docs/api.md": "x\n"}, ROOT),
        ({"PROGRESS.md": MARKED}, ROOT),
        ({"PROGRESS.md": MARKED, "DECISIONS.md": INDEX}, ROOT),
        ({"PROGRESS.md": MARKED, "DECISIONS.md": "# Decisions\n\nAn intro.\n"}, ROOT),
        ({"PROGRESS.md": MARKED, "DECISIONS.md": "# Why\n\n1. **SQL**: no ORM.\n"}, OWN),
        ({"PROGRESS.md": MARKED, "DECISIONS.md": "# Why\n\n- **SQL**: no ORM.\n"}, OWN),
        ({"PROGRESS.md": f"{START}\n"}, ROOT),
        ({"PROGRESS.md": "# Our log\n"}, OWN),
        ({"DECISIONS.md": "# Why\n\nProse.\n"}, OWN),
        ({"DECISIONS.md": INDEX}, OWN),
        ({"docs/decisions/0001-use-postgres.md": "# 1\n"}, OWN),
        ({"docs/progress/week-1.md": "# 1\n"}, OWN),
        ({"docs/spoolhq/PROGRESS.md": MARKED, "PROGRESS.md": MARKED}, OWN),
        # The same file as SpoolHQ's on macOS and Windows.
        ({"progress.md": "# Our log\n"}, OWN),
        ({"PROGRESS.md": MARKED, "Decisions.md": "# Why\n"}, OWN),
    ],
)
def test_the_home_of_a_repo(git_repo: Path, files: dict[str, str], home: NotesHome) -> None:
    commit(git_repo, files)
    assert notes_home(CommitFiles(git_repo, "HEAD")) == home
    assert notes_home(FolderFiles(git_repo)) == home


def test_a_commit_that_cant_be_read_is_an_error_not_an_empty_repo(git_repo: Path) -> None:
    with pytest.raises(GitError):
        notes_home(CommitFiles(git_repo, "0" * 40))


@pytest.mark.usefixtures("git_identity")
def test_a_linked_notes_file_is_the_repos_own(git_repo: Path) -> None:
    commit(git_repo, {"PROGRESS.md": MARKED, "adr.md": "# Why\n"})
    link(git_repo / "DECISIONS.md", Path("adr.md"))
    commit(git_repo, {})
    assert notes_home(CommitFiles(git_repo, "HEAD")) == OWN
    assert notes_home(FolderFiles(git_repo)) == OWN


@pytest.mark.parametrize(
    ("path", "root", "own"),
    [
        ("PROGRESS.md", True, False),
        ("docs/decisions/api.md", True, False),
        ("docs/progress/T01.md", True, False),
        ("docs/progress-archive.md", True, False),
        ("docs/spoolhq/x.md", True, True),
        ("docs/SpoolHQ/x.md", True, True),
        ("docs/spoolhq", True, True),
        ("docs/spoolhq-guide.md", False, False),
        ("src/PROGRESS.md", False, False),
    ],
)
def test_which_paths_only_spoolhq_writes(path: str, root: bool, own: bool) -> None:
    assert (is_notes_path(path, ROOT), is_notes_path(path, OWN)) == (root, own)


def test_everything_is_written_and_checked_in_the_own_folder(tmp_path: Path) -> None:
    (tmp_path / "DECISIONS.md").write_text("7 · Bad · nowhere.md\n", encoding="utf-8")
    note = RunNote("Full.", "Short.", (Decision("api", "Plural", "Why."),))
    assert write_notes(tmp_path, "T01", "One", note, DAY, OWN) == [
        "docs/spoolhq/progress/T01.md",
        "docs/spoolhq/PROGRESS.md",
        "docs/spoolhq/DECISIONS.md",
        "docs/spoolhq/decisions/api.md",
    ]
    index = tmp_path / "docs/spoolhq/DECISIONS.md"
    line = "001 · Plural · docs/spoolhq/decisions/api.md\n"
    assert index.read_text(encoding="utf-8") == f"# Decisions\n\n{line}"
    assert notes_problems(tmp_path, OWN) == []  # the repo's own index is never judged
    index.write_text(line + line.replace("001", "003"), encoding="utf-8")
    assert notes_problems(tmp_path, OWN)[0] == "docs/spoolhq/DECISIONS.md: 2 is missing"


def link(path: Path, target: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(target)
    except OSError:
        pytest.skip("symlinks need extra rights on this system")


@pytest.mark.parametrize("name", ["", "/progress", "/PROGRESS.md", "/DECISIONS.md", "/decisions"])
@pytest.mark.parametrize("inside", [True, False])
def test_a_link_in_the_own_folder_is_refused(tmp_path: Path, name: str, inside: bool) -> None:
    repo = tmp_path / "repo"
    target = (repo if inside else tmp_path) / "elsewhere"
    target.mkdir(parents=True)
    link(repo / f"docs/spoolhq{name}", target)
    note = RunNote("Full.", "Short.", (Decision("api", "Plural", "Why."),))
    with pytest.raises(NotesError, match="points outside the repository"):
        write_notes(repo, "T01", "One", note, DAY, OWN)
    assert list(target.iterdir()) == []


def test_a_file_where_the_own_folder_goes_is_refused(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/spoolhq").write_text("../../outside", encoding="utf-8")
    with pytest.raises(NotesError, match="points outside the repository"):
        write_notes(tmp_path, "T01", "One", RunNote("Full.", "Short."), DAY, OWN)

from pathlib import Path

import pytest

from spoolhq.services.git import GitError
from spoolhq.services.git.commit_folder import (
    LINK,
    SUBMODULE,
    branch_tips,
    read_blobs,
    tree_entries,
)
from tests.conftest import run_git
from tests.repo_plan import commit_plan, commit_special


def test_blobs_come_back_byte_for_byte(wt_repo: Path) -> None:
    files = {"a.md": b"one\r\ntwo\n", "b.md": b"", "c.bin": b"\x00\xff\n\n", "d.md": "é\n".encode()}
    commit = commit_plan(wt_repo, files)
    entries = tree_entries(wt_repo, commit, ".spoolhq")
    assert {path: entry.size for path, entry in entries.items()} == {
        f".spoolhq/{name}": len(data) for name, data in files.items()
    }
    shas = [entry.sha for entry in entries.values()]
    assert read_blobs(wt_repo, shas) == list(files.values())
    assert read_blobs(wt_repo, []) == []


def test_links_and_submodules_are_told_apart(wt_repo: Path) -> None:
    commit_special(wt_repo, ".spoolhq/link.md", LINK, "../README.md")
    commit_special(wt_repo, ".spoolhq/sub", SUBMODULE, "")
    entries = tree_entries(wt_repo, "HEAD", ".spoolhq")
    assert {path: entry.mode for path, entry in entries.items()} == {
        ".spoolhq/link.md": LINK,
        ".spoolhq/sub": SUBMODULE,
    }


def test_a_missing_folder_is_empty_and_a_missing_blob_an_error(wt_repo: Path) -> None:
    assert tree_entries(wt_repo, "HEAD", ".spoolhq") == {}
    with pytest.raises(GitError, match="cannot read"):
        read_blobs(wt_repo, ["0" * 40])
    with pytest.raises(GitError):
        read_blobs(wt_repo.parent, ["0" * 40])


def test_only_a_branch_of_that_very_name_has_a_tip(wt_repo: Path) -> None:
    run_git(wt_repo, "tag", "v1")
    assert branch_tips(wt_repo, "main") == (run_git(wt_repo, "rev-parse", "main").strip(), None)
    for name in ("v1", "main~0", "HEAD", "nope", "--all"):
        with pytest.raises(GitError):
            branch_tips(wt_repo, name)

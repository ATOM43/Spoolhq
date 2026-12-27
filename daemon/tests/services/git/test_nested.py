"""Finding, comparing and removing repositories below a worktree's root, without git (T133)."""

import os
import sys
import time
from pathlib import Path

import pytest

from spoolhq.services.git import NestedGitError, nested, remove_new, repositories
from tests.conftest import patch_module


def write(path: Path, text: str = "x\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    write(root / ".git", "gitdir: ../elsewhere\n")
    write(root / "src" / "a.py")
    return root


def test_every_entry_is_found_in_any_case_and_at_any_depth(tree: Path) -> None:
    write(tree / "a" / ".git" / "config")
    write(tree / "a" / ".git" / "modules" / ".git" / "config")  # part of the one above
    write(tree / "node_modules" / "p" / "q" / ".GIT", "gitdir: x\n")
    write(tree / "a" / ".gitignore")
    assert list(repositories(tree)) == ["a/.git", "node_modules/p/q/.GIT"]


def test_only_the_new_entry_goes(tree: Path) -> None:
    write(tree / "old" / ".git" / "config")
    before = repositories(tree)
    write(tree / "evil" / ".git" / "config")
    kept = write(tree / "evil" / "b", "b\n")
    file = write(tree / "far" / ".git", "gitdir: /somewhere\n")
    assert list(remove_new(tree, before)) == ["evil/.git", "far/.git"]
    assert kept.read_bytes() == b"b\n" and not file.exists() and file.parent.is_dir()
    assert repositories(tree) == before and (tree / ".git").is_file()


def test_a_link_goes_and_its_target_stays(tree: Path, tmp_path: Path, symlinks: None) -> None:
    config = write(tmp_path / "outside" / "config")
    write(tmp_path / "outside" / "deep" / ".git" / "config")
    (tree / "evil").mkdir()
    (tree / "evil" / ".git").symlink_to(tmp_path / "outside", target_is_directory=True)
    (tree / "linked").symlink_to(tmp_path / "outside", target_is_directory=True)  # not entered
    assert list(remove_new(tree, {})) == ["evil/.git"]
    assert not os.path.lexists(tree / "evil" / ".git")
    assert config.read_bytes() == b"x\n" and (tmp_path / "outside/deep/.git/config").is_file()


@pytest.mark.parametrize("name", ["config", "config.worktree", "commondir"])
def test_a_changed_config_is_an_error_and_nothing_is_removed(tree: Path, name: str) -> None:
    write(tree / "old" / ".git" / "config")
    before = repositories(tree)
    write(tree / "old" / ".git" / name, "changed\n")
    write(tree / "evil" / ".git" / "config")
    with pytest.raises(NestedGitError, match=r"^old/\.git was changed$"):
        list(remove_new(tree, before))
    assert (tree / "evil" / ".git").is_dir()


def test_the_config_a_git_file_leads_to_counts_and_other_files_do_not(tree: Path) -> None:
    write(tree / "sub" / ".git", "gitdir: ../../gitdir\n")
    shared = write(tree.parent / "shared" / "config")
    write(tree.parent / "gitdir" / "commondir", "../shared\n")
    before = repositories(tree)
    write(tree.parent / "gitdir" / "index", "new\n")
    assert repositories(tree) == before
    write(shared, "changed\n")
    assert repositories(tree) != before


def test_an_entry_that_is_gone_is_no_change(tree: Path) -> None:
    gone = write(tree / "sub" / ".git", "gitdir: x\n")
    before = repositories(tree)
    gone.unlink()
    assert list(remove_new(tree, before)) == []


def test_what_cannot_be_read_or_removed_names_its_path(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tree / "evil" / ".git" / "config")

    def refuse(*_: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(nested, "remove_path", refuse)
    with pytest.raises(NestedGitError, match=r"^cannot remove evil/\.git: Permission denied$"):
        list(remove_new(tree, {}))
    monkeypatch.setattr(nested, "_content", refuse)
    with pytest.raises(NestedGitError, match=r"^cannot read evil/\.git: Permission denied$"):
        repositories(tree)
    patch_module(monkeypatch, nested, "os", scandir=refuse)
    with pytest.raises(NestedGitError, match="^cannot read .*: Permission denied$"):
        repositories(tree)


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="a speed limit for one known system")
def test_fifty_thousand_files_take_under_three_seconds(tree: Path) -> None:
    for folder in range(500):
        parent = tree / "node_modules" / f"p{folder}"
        parent.mkdir(parents=True)
        for number in range(100):
            (parent / f"{number}.js").touch()
    write(parent / ".git" / "config")
    started = time.monotonic()
    assert list(repositories(tree)) == ["node_modules/p499/.git"]
    assert time.monotonic() - started < 3

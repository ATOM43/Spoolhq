"""services/git: deleting a tree without changing anything outside it."""

import os
import stat
import sys
from pathlib import Path

import pytest

from spoolhq.services.git import delete_tree, remove_path

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="POSIX permissions"
)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_a_locked_tree_goes_and_files_outside_keep_their_mode(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("x", encoding="utf-8")
    outside.chmod(0o400)
    tree = tmp_path / "tree"
    (tree / "closed" / "deeper").mkdir(parents=True)
    (tree / "link").symlink_to(outside)
    (tree / "closed" / "deeper" / "a.txt").write_text("x", encoding="utf-8")
    os.link(outside, tree / "hard")
    (tree / "closed" / "deeper").chmod(0)
    (tree / "closed").chmod(0)
    tree.chmod(0o500)
    assert delete_tree(tree) == []
    assert not tree.exists()
    assert mode(outside) == 0o400


def test_the_folder_around_it_is_never_unlocked(tmp_path: Path) -> None:
    around = tmp_path / "around"
    tree = around / "tree"
    tree.mkdir(parents=True)
    (tree / "a.txt").write_text("x", encoding="utf-8")
    around.chmod(0o500)
    try:
        assert delete_tree(tree) == [tree]
        assert mode(around) == 0o500
        with pytest.raises(PermissionError):
            remove_path(tree)
    finally:
        around.chmod(0o700)

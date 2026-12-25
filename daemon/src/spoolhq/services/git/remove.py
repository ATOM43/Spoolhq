"""Deleting from the disk: never through a symlink, and nothing outside the path given."""

import logging
import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)


def _unlock(path: str) -> bool:
    """Make a folder (on Windows also a file) ours to change; whether that changed its mode.

    Never a link, whose target would be changed instead, and on POSIX never a file: its
    mode doesn't matter there, and a hard link shares it with files elsewhere (pnpm's store).
    """
    try:
        mode = os.lstat(path).st_mode
        if stat.S_ISLNK(mode) or not (stat.S_ISDIR(mode) or os.name == "nt"):
            return False
        wanted = mode | stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC
        os.chmod(path, wanted)
    except OSError:
        return False
    return wanted != mode


def _clear_read_only_and_retry(
    func: Callable[..., object], path: str, exc: BaseException, root: str
) -> None:
    """Make the path, and its folder if that is inside ``root``, writable and retry once.

    Windows refuses to delete read-only files, and POSIX refuses to empty a read-only
    folder. A second failure propagates.
    """
    changed = _unlock(path)
    if path != root:
        _unlock(os.path.dirname(path))
    if func in (os.unlink, os.remove, os.rmdir):
        func(path)
    elif changed:  # a folder that couldn't be opened or listed
        for _, failure in _delete(Path(path)):
            raise failure
    else:
        raise exc


def _delete(root: Path) -> list[tuple[Path, BaseException]]:
    """Delete ``root`` and go on past what can't be deleted; returns that, with why."""
    failed: list[tuple[Path, BaseException]] = []

    def on_error(func: Callable[..., object], path: str, exc: BaseException) -> None:
        try:
            _clear_read_only_and_retry(func, path, exc, str(root))
        except OSError as again:
            # A folder that stays only because something in it does isn't worth naming.
            if not any(left.is_relative_to(path) for left, _ in failed):
                failed.append((Path(path), again))

    if root.is_symlink() or not root.is_dir():
        try:
            root.unlink(missing_ok=True)
        except OSError as exc:
            on_error(os.unlink, str(root), exc)
    else:
        shutil.rmtree(str(root), onexc=on_error)  # str: the handler compares paths
    return [(path, exc) for path, exc in failed if os.path.lexists(path)]


def delete_tree(root: Path) -> list[Path]:
    """Delete a folder tree, file or symlink; returns what is still there."""
    left = _delete(root)
    for path, exc in left:
        logger.warning("couldn't delete a path", extra={"path": str(path), "error": str(exc)})
    return [path for path, _ in left]


def remove_path(path: Path) -> None:
    """Delete a folder tree, file or symlink; the first failure is raised at the end."""
    for _, exc in _delete(path):
        raise exc

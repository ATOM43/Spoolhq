"""Git repositories below a worktree's root: submodules, installed packages, and those an
agent or a check made (T133).

``git add -A`` takes a folder with its own ``.git`` as a submodule, and git's next look at it
runs what that repository's config says, outside any sandbox. So SpoolHQ finds these entries
by itself, never with git, and never goes through a link. See
``docs/agents.md#a-repository-inside-the-worktree``.
"""

import hashlib
import os
import stat
from collections.abc import Iterator, Mapping
from pathlib import Path

from spoolhq.services.git.link import WorktreeLinkError
from spoolhq.services.git.remove import remove_path

_MAX_BYTES = 1024 * 1024


class NestedGitError(WorktreeLinkError):
    """A ``.git`` below the root was changed, or can't be read or removed."""


def _entries(worktree: Path) -> list[str]:
    """Every ``.git`` below the root, in any case, as a path from it with ``/``. The root's own
    is ``worktree_link``'s to check. NestedGitError for a folder that can't be read."""
    found, folders = [], [""]
    while folders:
        folder = folders.pop()
        try:
            with os.scandir(os.path.join(worktree, folder)) as entries:
                for entry in entries:
                    if entry.name.casefold() == ".git":
                        if folder or not _is_own(worktree, entry):
                            found.append(folder + entry.name)
                    elif entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                        folders.append(f"{folder}{entry.name}/")
        except OSError as exc:
            raise NestedGitError(f"cannot read {folder or worktree}: {_why(exc)}") from exc
    return sorted(found)


def _is_own(worktree: Path, entry: "os.DirEntry[str]") -> bool:
    """The worktree's own ``.git``, also where the disk spells it ``.GIT``."""
    own = worktree / ".git"
    return entry.name == ".git" or (
        os.path.lexists(own) and os.path.samestat(os.lstat(entry.path), os.lstat(own))
    )


def _content(path: Path) -> bytes:
    """What git would read there; a pipe or a folder has none."""
    if not path.is_file():
        return b"-"
    with path.open("rb") as file:
        return b"+%d:" % os.fstat(file.fileno()).st_size + file.read(_MAX_BYTES)


def _fingerprint(worktree: Path, name: str) -> str:
    """A hash of what decides the config git uses for the repository: the entry's kind and
    target, a ``.git`` file's content, and the config files of the folder it leads to."""
    path = worktree / name
    try:
        mode = os.lstat(path).st_mode
        parts = [b"%o" % stat.S_IFMT(mode)]
        if stat.S_ISLNK(mode):
            parts.append(os.fsencode(os.readlink(path)))
        folder = path
        if path.is_file():
            parts.append(_content(path))
            text = os.fsdecode(path.read_bytes()[:_MAX_BYTES])
            folder = path.parent / text.removeprefix("gitdir:").strip()
        common = _content(folder / "commondir")
        parts += [common, _content(folder / "config"), _content(folder / "config.worktree")]
        if common != b"-":
            shared = folder / os.fsdecode(common.partition(b":")[2]).strip()
            parts.append(_content(shared / "config"))
    except (OSError, ValueError) as exc:
        raise NestedGitError(f"cannot read {name}: {_why(exc)}") from exc
    return hashlib.sha256(b"\0".join(parts)).hexdigest()


def repositories(worktree: Path) -> dict[str, str]:
    """Each ``.git`` below the root with its fingerprint."""
    return {name: _fingerprint(worktree, name) for name in _entries(worktree)}


def remove_new(worktree: Path, before: Mapping[str, str]) -> Iterator[str]:
    """Remove each ``.git`` that isn't in ``before``, and only that: the files around it and
    what a link points to stay. Yields each one it removed. NestedGitError, with nothing
    removed, when one from ``before`` was changed; one that is gone is no change."""
    found = _entries(worktree)
    for name in found:
        if name in before and _fingerprint(worktree, name) != before[name]:
            raise NestedGitError(f"{name} was changed")
    for name in found:
        if name not in before:
            _remove(worktree / name, name)
            yield name


def _remove(path: Path, name: str) -> None:
    try:
        if path.is_junction():  # Windows: rmtree refuses one
            path.rmdir()
        else:
            remove_path(path)
    except OSError as exc:
        raise NestedGitError(f"cannot remove {name}: {_why(exc)}") from exc


def _why(exc: Exception) -> str:
    return getattr(exc, "strerror", None) or str(exc)

"""The files a ticket reads and no ticket creates (``inputs``): whether they are there.

A ticket works on a copy of the default branch, so only what is committed there counts.
Paths are untrusted: they are looked up in git's own list, a symlink never leads out of the
repository, and no file's content is read, only whether it is there and not empty.
"""

import os
import posixpath
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from spoolhq.services.git import GitError, run_git
from spoolhq.services.projects import Project, ProjectError, load_project
from spoolhq.services.scheduler.create import deletion_warnings
from spoolhq.services.tickets import Ticket, TicketMeta

InputState = Literal["missing", "empty", "uncommitted"]
STATES: dict[InputState, str] = {
    "missing": "missing",
    "empty": "there, but empty",
    "uncommitted": "there, but not committed",
}
WHAT_TO_DO = "Add the file and commit it"
_KEEP = ".gitkeep"
_LINK_MODE = "120000"
_MAX_LINKS = 10


@dataclass(frozen=True)
class InputProblem:
    path: str
    state: InputState
    ticket_ids: tuple[str, ...]

    def __str__(self) -> str:
        return f"{self.path} ({STATES[self.state]})"


@dataclass(frozen=True)
class _Entry:
    size: int
    link: str | None = None
    """The git object with a symlink's target; None for a file."""


class CommittedFiles:
    """The files of ``branch`` in ``repo``, plus ``extra`` (path → size) that will be there
    too. Raises GitError when git can't list them."""

    def __init__(self, repo: Path, branch: str, extra: Mapping[str, int] | None = None) -> None:
        self.repo = repo
        listed = run_git(["ls-tree", "-r", "-l", "-z", "--full-tree", f"refs/heads/{branch}"], repo)
        self._files = {path: _Entry(size) for path, size in (extra or {}).items()}
        for line in listed.check().stdout.split("\0"):
            info, tab, path = line.partition("\t")
            if tab and (fields := info.split())[1] == "blob":
                link = fields[2] if fields[0] == _LINK_MODE else None
                self._files[path] = _Entry(int(fields[3]), link)
        self._folders: dict[str, bool] = {}
        """Folder → whether it holds a file besides ``.gitkeep``."""
        for path in self._files:
            folder, _, name = path.rpartition("/")
            while folder and not self._folders.get(folder):
                self._folders[folder] = name != _KEEP
                folder = folder.rpartition("/")[0]

    def __contains__(self, path: str) -> bool:
        return path in self._files

    def _target(self, path: str) -> str | None:
        """``path`` with its symlinks followed; None when one leads out of the repository."""
        for _ in range(_MAX_LINKS):
            parts = path.split("/")
            for end in range(1, len(parts) + 1):
                at = "/".join(parts[:end])
                entry = self._files.get(at)
                if entry is not None and entry.link is not None:
                    break
            else:
                return path
            to = run_git(["cat-file", "blob", entry.link], self.repo).check().stdout
            if to.startswith("/") or "\\" in to or ":" in to:
                return None
            path = posixpath.normpath(posixpath.join(posixpath.dirname(at), to, *parts[end:]))
            if path == ".." or path.startswith("../"):
                return None
        return None

    def _committed(self, path: str) -> InputState | None:
        target = self._target(path)
        if target is None:
            return "missing"
        if entry := self._files.get(target):
            return None if entry.size else "empty"
        if target in self._folders:
            return None if self._folders[target] else "empty"
        return "missing"

    def _on_disk(self, path: str) -> InputState | None:
        """The same for the user's folder, where the file may wait for a commit."""
        root = os.path.realpath(self.repo)
        real = os.path.realpath(self.repo / path)
        if not Path(real).is_relative_to(root):
            return "missing"
        try:
            if os.path.isdir(real):
                found = any(name != _KEEP for _, _, names in os.walk(real) for name in names)
                return None if found else "empty"
            return None if os.path.getsize(real) else "empty"
        except OSError:
            return "missing"

    def problem(self, path: str) -> InputState | None:
        """What is wrong with ``path``; None when it is there and not empty."""
        committed = self._committed(path)
        if committed is None:
            return None
        waiting = self._on_disk(path)
        if waiting is None:
            return "uncommitted"
        return "empty" if "empty" in (committed, waiting) else "missing"


def input_problems(
    tickets: Iterable[Ticket], settings: Project, extra: Mapping[str, int] | None = None
) -> list[InputProblem]:
    """What isn't fine among the tickets' inputs on the default branch, once per path with the
    tickets that need it. GitError when the branch can't be read."""
    needed: dict[str, list[str]] = {}
    for ticket in tickets:
        for path in ticket.meta.inputs:
            needed.setdefault(path, []).append(ticket.id)
    if not needed:
        return []
    files = CommittedFiles(settings.repo_path, settings.default_branch, extra)
    found = ((path, files.problem(path), tuple(ids)) for path, ids in needed.items())
    return [InputProblem(path, state, ids) for path, state, ids in found if state is not None]


def save_warnings(project: str, meta: TicketMeta, *, projects_dir: Path) -> list[str]:
    """What a saved ticket names that isn't in the repository yet: ``allow_deletions`` globs
    that match no file, and ``inputs``."""
    return [
        *deletion_warnings(project, meta.allow_deletions, projects_dir=projects_dir),
        *_input_warnings(project, meta.inputs, projects_dir),
    ]


def _input_warnings(project: str, paths: Sequence[str], projects_dir: Path) -> Iterator[str]:
    """A warning for each of a saved ticket's ``inputs`` that isn't fine yet; none when the
    repository can't be read."""
    if not paths:
        return
    try:
        settings = load_project(project, projects_dir=projects_dir)
        files = CommittedFiles(settings.repo_path, settings.default_branch)
        found = [(path, files.problem(path)) for path in paths]
    except (ProjectError, GitError):
        return
    for path, state in found:
        if state is not None:
            yield f"inputs: {path!r} is {STATES[state]}. {WHAT_TO_DO} before the ticket starts"

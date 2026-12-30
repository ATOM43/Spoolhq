"""A plan in the repository: ``.spoolhq/`` as it is in the default branch's last commit.

Only the commit counts, so an uncommitted edit, another checked-out branch or an agent's
worktree changes nothing. The files come from whoever can push, so they are untrusted: no
link or submodule is followed, a file that is too large or isn't text isn't read, and
nothing is read of a folder that is too large as a whole.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from math import ceil
from pathlib import Path

from spoolhq.services.git import GitError
from spoolhq.services.git.commit_folder import (
    LINK,
    SUBMODULE,
    TreeEntry,
    branch_tip,
    read_blobs,
    tree_entries,
)
from spoolhq.services.projects.errors import FILE_NAME, PLAN_DIR, ProjectError
from spoolhq.services.projects.folders import CONTEXT_FILE, TICKETS_DIR

MB = 1024 * 1024
MAX_BYTES = MB
MAX_FILES = 2_000
MAX_TOTAL_BYTES = 50 * MB
KEPT_COMMITS = 16


@dataclass(frozen=True)
class CommittedPlan:
    commit: str
    files: Mapping[str, bytes]
    """Path in ``.spoolhq/`` → content: the settings, the spec and ``tickets/*.md``."""
    refused: Mapping[str, str]
    """Path in ``.spoolhq/`` (``""``: the folder itself) → why it isn't read."""

    def read(self, path: str) -> bytes | None:
        """The file, None when there is none; ProjectError naming it, or the folder, when it
        is refused."""
        for refused in ("", path):
            if refused in self.refused:
                raise ProjectError(self._problem(refused))
        return self.files.get(path)

    def problems(self) -> list[str]:
        """Why the plan as a whole can't be read; a refused ticket only fails itself."""
        return [self._problem(path) for path in sorted(self.refused) if "/" not in path]

    def ticket_names(self) -> list[str]:
        """Every file in ``tickets/``, refused ones too."""
        prefix = f"{TICKETS_DIR}/"
        paths = {*self.files, *self.refused}
        return sorted(path.removeprefix(prefix) for path in paths if path.startswith(prefix))

    def _problem(self, path: str) -> str:
        name = f"{PLAN_DIR}/{path}"
        # The name is untrusted: one with a line break must not look like a second problem.
        return f"{name if name.isprintable() else repr(name)}: {self.refused[path]}"


def read_committed(repo: Path, branch: str) -> CommittedPlan:
    """The plan at the tip of ``branch``: one git call, and two more for a new commit. No
    ``.spoolhq/`` is an empty plan. ProjectError when git can't read it."""
    try:
        return _read(repo, branch_tip(repo, branch))
    except GitError as exc:
        raise ProjectError(f"cannot read the plan in the repository: {exc}") from exc


@lru_cache(maxsize=KEPT_COMMITS)
def _read(repo: Path, commit: str) -> CommittedPlan:
    wanted: dict[str, str] = {}
    refused: dict[str, str] = {}
    entries = tree_entries(repo, commit, PLAN_DIR)
    if why := _too_large(entries):
        return CommittedPlan(commit, {}, {"": why})
    for full, entry in entries.items():
        path = full.removeprefix(PLAN_DIR).removeprefix("/")
        if not _is_ours(path):
            continue
        if why := _refusal(path, entry):
            refused[path] = why
        elif path in (FILE_NAME, CONTEXT_FILE) or path.endswith(".md"):
            wanted[path] = entry.sha
    files = dict(zip(wanted, read_blobs(repo, list(wanted.values())), strict=True))
    for path, data in files.items():
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            refused[path] = f"not UTF-8 text (invalid byte at offset {exc.start})"
    return CommittedPlan(commit, {p: d for p, d in files.items() if p not in refused}, refused)


def _too_large(entries: Mapping[str, TreeEntry]) -> str | None:
    """Told from the tree alone. Files that aren't read count too."""
    if len(entries) > MAX_FILES:
        return f"has {len(entries):,} files, at most {MAX_FILES:,}"
    size = sum(entry.size for entry in entries.values())
    if size > MAX_TOTAL_BYTES:
        return f"has {ceil(size / MB):,} MB, at most {MAX_TOTAL_BYTES // MB} MB"
    return None


def _is_ours(path: str) -> bool:
    """``features/``, ``bugs/`` and anything else unknown is ignored, like a hidden file."""
    folder, _, name = path.partition("/")
    if folder != TICKETS_DIR:
        return path in ("", FILE_NAME, CONTEXT_FILE)
    return "/" not in name and not name.startswith(".")


def _refusal(path: str, entry: TreeEntry) -> str | None:
    if entry.mode == LINK:
        return "is a link, and links are not followed"
    if entry.mode == SUBMODULE:
        return "is a submodule, which is not read"
    if path in ("", TICKETS_DIR):
        return "is a file, not a folder"
    return "is over 1 MB" if entry.size > MAX_BYTES else None

"""A plan in the repository: ``.spoolhq/`` as it is in the default branch's last commit.

Only the commit counts, so an uncommitted edit, another checked-out branch or an agent's
worktree changes nothing. The files come from whoever can push, so they are untrusted: no
link or submodule is followed, a file that is too large or isn't text isn't read, and
nothing is read of a folder that is too large as a whole.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil
from pathlib import Path

from spoolhq.services.git import GitError
from spoolhq.services.git.commit_folder import (
    LINK,
    SUBMODULE,
    TreeEntry,
    branch_tips,
    read_blobs,
    tree_entries,
)
from spoolhq.services.projects.committed_notes import NOTE_PATHS, noted_tickets, to_read
from spoolhq.services.projects.errors import FILE_NAME, PLAN_DIR, ProjectError
from spoolhq.services.projects.folders import (
    BRIEF_DIRS,
    CONTEXT_FILE,
    SETUP_NAME,
    TEMPLATE_FILE,
    TICKETS_DIR,
)

MB = 1024 * 1024
MAX_BYTES = MB
MAX_FILES = 2_000
MAX_TOTAL_BYTES = 50 * MB
KEPT_COMMITS = 16
EXTRAS = (TEMPLATE_FILE, SETUP_NAME)
"""A project loads without them, so one that can't be read only fails itself."""
PLAN_FILES = (FILE_NAME, CONTEXT_FILE, *EXTRAS)


@dataclass(frozen=True)
class CommittedPlan:
    commit: str
    files: Mapping[str, bytes]
    """Path in ``.spoolhq/`` → content: ``PLAN_FILES``, ``tickets/*.md``, ``features/*.md``
    and ``bugs/*.md``."""
    refused: Mapping[str, str]
    """Path in ``.spoolhq/`` (``""``: the folder itself) → why it isn't read."""
    notes: frozenset[str] = frozenset()
    """The tickets with a progress note in the commit."""
    remote: str | None = None
    """The remote's default branch as last fetched; only of the plan at a branch's tip."""

    def read(self, path: str) -> bytes | None:
        """The file, None when there is none; ProjectError naming it, or the folder, when it
        is refused."""
        for refused in ("", path):
            if refused in self.refused:
                raise ProjectError(self._problem(refused))
        return self.files.get(path)

    def problems(self) -> list[str]:
        """Why the plan as a whole can't be read; a refused ticket or brief only fails
        itself."""
        alone = (*EXTRAS, *BRIEF_DIRS)
        whole = [path for path in sorted(self.refused) if "/" not in path and path not in alone]
        return [self._problem(path) for path in whole]

    def refusals(self) -> list[str]:
        """Every file of the plan that SpoolHQ doesn't read, and why."""
        return [self._problem(path) for path in sorted(self.refused)]

    def ticket_names(self) -> list[str]:
        """Every file in ``tickets/``, refused ones too."""
        return self._names(TICKETS_DIR)

    def brief_paths(self) -> list[str]:
        """The path in ``.spoolhq/`` of every file in ``features/`` and ``bugs/``, likewise."""
        return [f"{folder}/{name}" for folder in BRIEF_DIRS for name in self._names(folder)]

    def _names(self, folder: str) -> list[str]:
        prefix = f"{folder}/"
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
        commit, remote = branch_tips(repo, branch)
        return replace(_read(repo, commit), remote=remote)
    except GitError as exc:
        raise ProjectError(f"cannot read the plan in the repository: {exc}") from exc


@lru_cache(maxsize=KEPT_COMMITS)
def _read(repo: Path, commit: str) -> CommittedPlan:
    entries = tree_entries(repo, commit, PLAN_DIR, *NOTE_PATHS)
    others = {path: entries.pop(path) for path in [*entries] if path.split("/")[0] != PLAN_DIR}
    notes = to_read(others)
    texts: dict[str, bytes] = {}

    def read(wanted: Mapping[str, str]) -> Sequence[bytes]:
        blobs = read_blobs(repo, [*wanted.values(), *notes.values()])
        texts.update(zip(notes, blobs[len(wanted) :], strict=True))
        return blobs[: len(wanted)]

    plan = _plan(commit, entries, read)
    return replace(plan, notes=noted_tickets(others, texts))


def read_commit(repo: Path, commit: str) -> CommittedPlan:
    """The plan in ``commit``, whatever branch has it. Raises GitError."""
    return _read(repo, commit)


def with_files(repo: Path, plan: CommittedPlan, files: Mapping[str, bytes | None]) -> CommittedPlan:
    """What ``plan`` would be with ``files`` (None: deleted). ProjectError when git can't read
    it."""
    try:
        entries = tree_entries(repo, plan.commit, PLAN_DIR)
    except GitError as exc:
        raise ProjectError(f"cannot read the plan in the repository: {exc}") from exc
    for path, data in files.items():
        full = f"{PLAN_DIR}/{path}"
        entries.pop(full, None)
        if data is not None:
            entries[full] = TreeEntry("100644", "", len(data))
    there = {**plan.files, **{path: data for path, data in files.items() if data is not None}}
    return _plan(plan.commit, entries, lambda wanted: [there.get(path, b"") for path in wanted])


def _plan(
    commit: str,
    entries: Mapping[str, TreeEntry],
    read: Callable[[Mapping[str, str]], Sequence[bytes]],
) -> CommittedPlan:
    """The plan of these ``entries``; ``read`` gives the contents of path → blob."""
    wanted: dict[str, str] = {}
    refused: dict[str, str] = {}
    if why := _too_large(entries):
        return CommittedPlan(commit, {}, {"": why})
    for full, entry in entries.items():
        path = full.removeprefix(PLAN_DIR).removeprefix("/")
        if not _is_ours(path):
            continue
        if why := _refusal(path, entry):
            refused[path] = why
        elif path in PLAN_FILES or path.endswith(".md"):
            wanted[path] = entry.sha
    files = dict(zip(wanted, read(wanted), strict=True))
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
    """Anything unknown is ignored, like a hidden file."""
    folder, _, name = path.partition("/")
    if folder not in (TICKETS_DIR, *BRIEF_DIRS):
        return path in ("", *PLAN_FILES)
    return "/" not in name and not name.startswith(".")


def _refusal(path: str, entry: TreeEntry) -> str | None:
    if entry.mode == LINK:
        return "is a link, and links are not followed"
    if entry.mode == SUBMODULE:
        return "is a submodule, which is not read"
    if path in ("", TICKETS_DIR, *BRIEF_DIRS):
        return "is a file, not a folder"
    return "is over 1 MB" if entry.size > MAX_BYTES else None

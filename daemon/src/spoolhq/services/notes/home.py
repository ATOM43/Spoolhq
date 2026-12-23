"""Where SpoolHQ keeps its notes in a repository: at the root, or in ``docs/spoolhq``.

A repository may already use ``PROGRESS.md``, ``DECISIONS.md``, ``docs/progress/`` or
``docs/decisions/`` for its own documents, which SpoolHQ never edits. ``notes_home``
decides from the files alone, so the same commit always gives the same answer.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from spoolhq.core.repo_files import read_repo_text

OWN_DIR: Literal["docs/spoolhq"] = "docs/spoolhq"
ARCHIVE = "docs/progress-archive.md"
START = "<!-- spoolhq:recent:start -->"
END = "<!-- spoolhq:recent:end -->"
INDEX_LINE = re.compile(r"(\d+) · (.*) · ([^·]+\.md)")
_FLAT_ENTRY = re.compile(r"(\d+\.|[-*]) ")
KEPT_IN_OWN_DIR = (
    f"SpoolHQ keeps its notes in {OWN_DIR}. Your own notes files aren't changed."  # also in the app
)


@dataclass(frozen=True)
class NotesHome:
    """One of ``ROOT`` and ``OWN``; its paths are repo-relative."""

    folder: Literal[".", "docs/spoolhq"]
    progress: str
    progress_dir: str
    decisions: str
    decisions_dir: str

    @property
    def own(self) -> bool:
        return self.folder == OWN_DIR


ROOT = NotesHome(".", "PROGRESS.md", "docs/progress", "DECISIONS.md", "docs/decisions")
OWN = NotesHome(
    OWN_DIR,
    f"{OWN_DIR}/PROGRESS.md",
    f"{OWN_DIR}/progress",
    f"{OWN_DIR}/DECISIONS.md",
    f"{OWN_DIR}/decisions",
)


class NotesFiles(Protocol):
    """What ``notes_home`` reads: a commit (``services.git.CommitFiles``) or a folder."""

    def names(self, folder: str) -> Collection[str]:
        """The names in ``folder`` (``""``: the root); empty when it isn't a folder."""
        ...

    def read(self, path: str) -> str | None:
        """The file's text; ``None`` when it is missing, a folder or a symlink."""
        ...


class FolderFiles:
    """``NotesFiles`` of a folder on disk; no symlink is followed."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def names(self, folder: str) -> Collection[str]:
        path = self.root / folder
        if folder and path.is_symlink() or not path.is_dir():
            return ()
        return [entry.name for entry in path.iterdir()]

    def read(self, path: str) -> str | None:
        file = self.root / path
        # By its exact name: a case-insensitive disk also opens "decisions.md" as this file.
        listed = file.parent.is_dir() and any(e.name == file.name for e in file.parent.iterdir())
        return read_repo_text(file) if listed else None


def has_marker(text: str) -> bool:
    return any(line.strip() in (START, END) for line in text.splitlines())


def _split_layout(text: str) -> bool:
    """Index lines, or only a heading and intro: nothing that reads as a flat entry."""
    lines = text.splitlines()
    return any(INDEX_LINE.fullmatch(line.strip()) for line in lines) or not any(
        _FLAT_ENTRY.match(line) for line in lines
    )


def notes_home(files: NotesFiles) -> NotesHome:
    """``OWN`` once SpoolHQ has written there, or when the repo has notes files that aren't
    SpoolHQ's; else ``ROOT``. The merge passes main's commit, so a branch can't choose."""
    if "PROGRESS.md" in files.names(OWN_DIR):
        return OWN
    # Any case counts as taken: on macOS and Windows "progress.md" is the same file.
    root = {name.casefold() for name in files.names("")}
    docs = {name.casefold() for name in files.names("docs")}
    progress = files.read(ROOT.progress)
    if progress is not None and has_marker(progress):
        decisions = files.read(ROOT.decisions)
        if decisions is None:
            return OWN if "decisions.md" in root else ROOT
        return ROOT if _split_layout(decisions) else OWN
    taken = root & {"progress.md", "decisions.md"} or docs & {"progress", "decisions"}
    return OWN if taken else ROOT


def is_notes_path(path: str, home: NotesHome) -> bool:
    """A file only SpoolHQ writes: an agent's diff must not add or change it. ``docs/spoolhq``
    always is; the root's notes files only while they are SpoolHQ's."""
    if f"{path.casefold()}/".startswith(f"{OWN_DIR}/"):
        return True
    return not home.own and (
        path in (ROOT.progress, ROOT.decisions, ARCHIVE)
        or path.startswith((f"{ROOT.decisions_dir}/", f"{ROOT.progress_dir}/"))
    )

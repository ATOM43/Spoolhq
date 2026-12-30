"""Which tickets have a progress note in a commit: SpoolHQ writes one with every merge, so
such a ticket is done (T138).

A note counts only where SpoolHQ's notes are in that commit (``notes_home``): the user's own
``docs/progress/`` says nothing.
"""

from collections.abc import Collection, Mapping

from spoolhq.core.ids import TICKET_ID_RE
from spoolhq.services.git.commit_folder import TreeEntry
from spoolhq.services.notes import OWN, ROOT, notes_home

MAX_BYTES = 1024 * 1024
NOTE_PATHS = (ROOT.progress, ROOT.decisions, ROOT.progress_dir, OWN.progress, OWN.progress_dir)
"""Everything ``noted_tickets`` looks at."""


def _is_file(entry: TreeEntry | None) -> bool:
    return entry is not None and entry.mode.startswith("100")


def to_read(entries: Mapping[str, TreeEntry]) -> dict[str, str]:
    """The files (path → blob) whose text tells where the notes are."""
    if OWN.progress in entries:
        return {}  # it settles that
    found = {path: entries.get(path) for path in (ROOT.progress, ROOT.decisions)}
    return {p: e.sha for p, e in found.items() if e and _is_file(e) and e.size <= MAX_BYTES}


class _Files:
    """``NotesFiles`` of the entries of ``NOTE_PATHS``."""

    def __init__(self, entries: Mapping[str, TreeEntry], texts: Mapping[str, bytes]) -> None:
        self.entries, self.texts = entries, texts

    def names(self, folder: str) -> Collection[str]:
        prefix = f"{folder}/" if folder else ""
        below = (path.removeprefix(prefix) for path in self.entries if path.startswith(prefix))
        return {path.split("/")[0] for path in below}

    def read(self, path: str) -> str | None:
        data = self.texts.get(path)
        return None if data is None else data.decode("utf-8", "replace")


def noted_tickets(entries: Mapping[str, TreeEntry], texts: Mapping[str, bytes]) -> frozenset[str]:
    """The ids with a note. ``entries`` are those of ``NOTE_PATHS``, ``texts`` of ``to_read``."""
    prefix = f"{notes_home(_Files(entries, texts)).progress_dir}/"
    names = (
        path.removeprefix(prefix).removesuffix(".md")
        for path, entry in entries.items()
        if path.startswith(prefix) and path.endswith(".md") and _is_file(entry)
    )
    return frozenset(name for name in names if TICKET_ID_RE.fullmatch(name))

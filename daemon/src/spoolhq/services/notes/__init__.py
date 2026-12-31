"""Notes: the run note an implementer hands back, and the notes files SpoolHQ writes.

``notes_home`` says where those files are: at the repository's root, or in
``docs/spoolhq`` when the repository has notes files of its own. ``parse_run_note`` reads
and cleans the agent's ``<run-note>`` block; ``write_notes`` writes a merged ticket's full
note, its progress entry and its decisions there; ``notes_problems`` checks those files.
Agents never write them (``is_notes_path``), and SpoolHQ never edits any other notes file.
This package imports no other service. See ``docs/integration.md``.
"""

from spoolhq.services.notes.check import notes_problems
from spoolhq.services.notes.home import (
    ARCHIVE,
    END,
    KEPT_IN_OWN_DIR,
    OWN,
    ROOT,
    START,
    FolderFiles,
    NotesHome,
    is_notes_path,
    notes_home,
)
from spoolhq.services.notes.note import (
    NO_NOTE,
    Decision,
    RunNote,
    RunNoteError,
    clean_text,
    clean_title,
    parse_run_note,
)
from spoolhq.services.notes.supersede import mark_superseded, recorded_decisions
from spoolhq.services.notes.write import NO_ENTRIES, NotesError, bare_note, write_notes

__all__ = [
    "NO_ENTRIES",
    "bare_note",
    "ARCHIVE",
    "END",
    "KEPT_IN_OWN_DIR",
    "NO_NOTE",
    "OWN",
    "ROOT",
    "START",
    "Decision",
    "FolderFiles",
    "NotesError",
    "NotesHome",
    "RunNote",
    "RunNoteError",
    "clean_text",
    "clean_title",
    "is_notes_path",
    "mark_superseded",
    "notes_home",
    "notes_problems",
    "parse_run_note",
    "recorded_decisions",
    "write_notes",
]

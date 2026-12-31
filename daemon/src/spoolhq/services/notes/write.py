"""Writing a merged ticket's notes into the repository, byte-exact outside what is added.

The paths come from the repository's ``NotesHome`` (``home.py``); the names below are its
root ones. ``PROGRESS.md``: the newest entries, each a heading and the run note's short summary,
sit between the ``spoolhq:recent`` markers, newest first; a sixth deletes the oldest, whose
full note is already in ``docs/progress/T<NN>.md``. Nothing outside the markers is
rewritten, and ``docs/progress-archive.md`` (the old layout) is never read or written.
Decisions: each goes to ``docs/decisions/<area>.md`` as ``NNN. title`` with its text
indented, plus an index line in ``DECISIONS.md``.
Files are read and written as bytes (``surrogateescape``), so undecodable bytes and line
endings survive. See ``docs/integration.md``.
"""

import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path, PurePosixPath

from spoolhq.core.ids import check_ticket_id
from spoolhq.services.notes.home import END, INDEX_LINE, OWN_DIR, START, NotesHome, has_marker
from spoolhq.services.notes.note import Decision, RunNote, clean_title

RECENT = 5
ENTRY_LINE = re.compile(r"(\d+)\. (.*)")

_PROGRESS_HEADING = "# Progress\n"
NO_ENTRIES = f"{_PROGRESS_HEADING}\n{START}\n{END}\n"
"""``PROGRESS.md`` before the first entry; its markers say that the notes are SpoolHQ's."""
_DECISIONS_HEADING = "# Decisions\n"


class NotesError(Exception):
    """The notes files can't be written as they are (broken markers, a path outside)."""


def _target(repo: Path, rel: str) -> Path:
    root = repo.resolve()
    path = (root / rel).resolve()
    # In SpoolHQ's own folder no link is followed at all, not even one inside the repo; git
    # checks a link out as a plain file where it can't make links (Windows).
    folders = [root / part for part in PurePosixPath(rel).parents]
    linked = rel.startswith(f"{OWN_DIR}/") and (
        (root / rel).is_symlink()
        or any(f.is_symlink() or (f.exists() and not f.is_dir()) for f in folders)
    )
    if linked or not path.is_relative_to(root):
        raise NotesError(f"{rel} points outside the repository")
    return path


def read_note_file(repo: Path, rel: str) -> str | None:
    path = _target(repo, rel)
    return path.read_bytes().decode("utf-8", "surrogateescape") if path.is_file() else None


def write_note_file(repo: Path, rel: str, text: str) -> None:
    path = _target(repo, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8", "surrogateescape"))


def _append(text: str, added: str) -> str:
    return text + ("" if not text or text.endswith("\n") else "\n") + added


def write_notes(
    repo: Path, ticket_id: str, title: str, note: RunNote, merged_on: date, home: NotesHome
) -> list[str]:
    """Write the ticket's full note, its progress entry and its decisions; the
    repo-relative paths changed. ``ticket_id`` becomes a path, so it is checked first."""
    try:
        check_ticket_id(ticket_id)
    except ValueError as exc:
        raise NotesError(str(exc)) from None
    heading = f"{ticket_id} · {clean_title(title)} ({merged_on.isoformat()})"
    full = f"{home.progress_dir}/{ticket_id}.md"
    write_note_file(repo, full, f"# {heading}\n\n{note.progress}\n")
    written = [full, *_progress(repo, home.progress, f"### {heading}\n\n{note.summary}\n")]
    return written + _decisions(repo, home, note.decisions)


def bare_note(ticket_id: str, title: str, text: str, on: date, home: NotesHome) -> dict[str, str]:
    """A ticket's note alone, without an entry in ``PROGRESS.md``: path → text."""
    heading = f"{check_ticket_id(ticket_id)} · {clean_title(title)} ({on.isoformat()})"
    return {f"{home.progress_dir}/{ticket_id}.md": f"# {heading}\n\n{text}\n"}


def managed_span(lines: Sequence[str], name: str) -> tuple[int, int]:
    """The indexes of the start and end marker lines of ``name`` (``PROGRESS.md``);
    NotesError unless there is exactly one of each, in order."""
    starts = [i for i, line in enumerate(lines) if line.strip() == START]
    ends = [i for i, line in enumerate(lines) if line.strip() == END]
    if len(starts) != 1 or len(ends) != 1 or starts[0] > ends[0]:
        raise NotesError(f"{name} needs exactly one spoolhq:recent start and end marker")
    return starts[0], ends[0]


def _progress(repo: Path, name: str, entry: str) -> list[str]:
    text = read_note_file(repo, name) or _PROGRESS_HEADING
    if not has_marker(text):
        text = _append(text, f"\n{START}\n{END}\n")
    lines = text.splitlines(keepends=True)
    first, last = managed_span(lines, name)
    head, entries = split_entries(lines[first + 1 : last])
    managed = "\n".join([*head, entry, *entries[: RECENT - 1]])  # the oldest past five goes
    write_note_file(
        repo, name, "".join(lines[: first + 1]) + "\n" + managed + "\n" + "".join(lines[last:])
    )
    return [name]


def split_entries(lines: Sequence[str]) -> tuple[list[str], list[str]]:
    """The managed part's text before the first entry (kept if not blank) and its
    ``### `` entries, each without trailing blank lines."""
    chunks: list[list[str]] = [[]]
    for line in lines:
        if line.startswith("### "):
            chunks.append([])
        chunks[-1].append(line)
    head, *entries = ["".join(chunk).strip("\r\n") for chunk in chunks]
    return ([head + "\n"] if head.strip() else []), [e.rstrip() + "\n" for e in entries]


def _entry(number: int, decision: Decision) -> str:
    body = "".join(f"    {line}\n" for line in decision.text.splitlines())
    return f"{number:03d}. {decision.title}\n{body}"


def _decisions(repo: Path, home: NotesHome, decisions: tuple[Decision, ...]) -> list[str]:
    text = read_note_file(repo, home.decisions)
    written = [home.decisions] if text is None else []
    text = _DECISIONS_HEADING if text is None else text
    index = [int(m[1]) for line in text.splitlines() if (m := INDEX_LINE.fullmatch(line.strip()))]
    number = max(index, default=0)
    for decision in decisions:
        number += 1
        rel = f"{home.decisions_dir}/{decision.area}.md"
        area = read_note_file(repo, rel) or f"# Decisions · {decision.area}\n"
        write_note_file(repo, rel, _append(area, "\n" + _entry(number, decision)))
        last = next((line for line in reversed(text.splitlines()) if line.strip()), "")
        gap = "" if INDEX_LINE.fullmatch(last.strip()) else "\n"
        text = _append(text, f"{gap}{number:03d} · {decision.title} · {rel}\n")
        written.append(rel)
    if decisions or written:
        write_note_file(repo, home.decisions, text)
    return list(dict.fromkeys([*written, home.decisions] if decisions else written))

"""A decision that a merged ticket replaced (T126): which decisions there are, and the mark
SpoolHQ puts on one. The entry stays readable; everything but the mark keeps its bytes.
"""

import re
from collections.abc import Collection
from pathlib import Path, PurePosixPath

from spoolhq.services.notes.home import INDEX_LINE, NotesFiles, NotesHome
from spoolhq.services.notes.note import clean_title
from spoolhq.services.notes.write import ENTRY_LINE, read_note_file, write_note_file

_MARKED = re.compile(r"\(superseded by T\d+\)\s*$")
_BOLD_TITLE = re.compile(r"\d+\. \*\*(.+?)(?=\*\*)")


def _indexed(text: str, home: NotesHome) -> dict[int, tuple[int, re.Match[str], str]]:
    """Number → its index line's place, match and area file; only files directly in the
    decisions folder, since an index line is untrusted text."""
    found: dict[int, tuple[int, re.Match[str], str]] = {}
    for at, line in enumerate(text.splitlines()):
        match = INDEX_LINE.fullmatch(line.strip())
        area = match[3].strip() if match else ""
        if match and area == f"{home.decisions_dir}/{PurePosixPath(area).name}":
            found.setdefault(int(match[1]), (at, match, area))
    return found


def _entry_at(lines: list[str], number: int) -> int | None:
    numbered = ((at, ENTRY_LINE.match(line)) for at, line in enumerate(lines))
    return next((at for at, match in numbered if match and int(match[1]) == number), None)


def recorded_decisions(files: NotesFiles, home: NotesHome) -> dict[int, str]:
    """Every decision with an index line and an entry: its number and its area file."""
    found: dict[int, str] = {}
    texts: dict[str, list[str]] = {}
    for number, (_, _, area) in _indexed(files.read(home.decisions) or "", home).items():
        if area not in texts:
            texts[area] = (files.read(area) or "").splitlines()
        if _entry_at(texts[area], number) is not None:
            found[number] = area
    return found


def _marked_entry(lines: list[str], at: int, mark: str, note: str) -> None:
    """Mark the title of the entry at ``at`` and add ``note`` under its text."""
    line = lines[at]
    text = line.rstrip()
    eol = line[len(line.rstrip("\r\n")) :] or "\n"
    bold = _BOLD_TITLE.match(text)
    end = bold.end() if bold else len(text)
    lines[at] = text[:end] + mark + line[end:]
    last = at
    # As the entry is read: up to its first line that is blank or not indented.
    while last + 1 < len(lines) and lines[last + 1][:1].isspace() and lines[last + 1].strip():
        last += 1
    if not lines[last].endswith(("\n", "\r")):
        lines[last] += eol
    lines.insert(last + 1, f"    {note}{eol}")


def mark_superseded(
    repo: Path, home: NotesHome, numbers: Collection[int], ticket_id: str, title: str
) -> list[str]:
    """Mark each decision in ``numbers`` as replaced by ``ticket_id``, in its entry and its
    index line alike; the repo-relative paths changed. One already marked, or that isn't
    there, is left alone."""
    changed: set[str] = set()
    mark, note = f" (superseded by {ticket_id})", f"Superseded by {ticket_id}: {clean_title(title)}"
    for number in sorted(set(numbers)):
        text = read_note_file(repo, home.decisions) or ""
        if number not in (indexed := _indexed(text, home)):
            continue
        at, match, area = indexed[number]
        entries = (read_note_file(repo, area) or "").splitlines(keepends=True)
        entry = _entry_at(entries, number)
        if entry is None or _MARKED.search(match[2]):
            continue
        _marked_entry(entries, entry, mark, note)
        index = text.splitlines(keepends=True)
        end = len(index[at]) - len(index[at].lstrip()) + match.end(2)
        index[at] = index[at][:end] + mark + index[at][end:]
        write_note_file(repo, area, "".join(entries))
        write_note_file(repo, home.decisions, "".join(index))
        changed |= {area, home.decisions}
    return sorted(changed)

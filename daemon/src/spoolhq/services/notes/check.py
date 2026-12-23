"""Checking the notes files: ``PROGRESS.md``'s entries and ``DECISIONS.md``'s index.

Only the files of the repository's ``NotesHome`` are read; the names below are its root
ones. ``PROGRESS.md``: between the ``spoolhq:recent`` markers at most five entries, each at
most 80 words below its ``### T<NN> · …`` heading and each with its full note in
``docs/progress/T<NN>.md`` (what makes deleting the oldest safe). A file without markers
has no entries; ``docs/progress-archive.md`` is ignored.

Decisions: only the split layout has anything to match: a ``DECISIONS.md`` without index lines
(flat, or just a heading) passes. Every index line must have exactly one entry in
``docs/decisions/*.md`` and the reverse, numbers run 1..N without gaps or duplicates,
and each index title is its entry's heading (``N. title``, or the bold part of
``N. **title** …``).
"""

import re
from collections import Counter
from pathlib import Path

from spoolhq.services.notes.home import INDEX_LINE, NotesHome, has_marker
from spoolhq.services.notes.note import MAX_SUMMARY_WORDS
from spoolhq.services.notes.write import (
    ENTRY_LINE,
    RECENT,
    NotesError,
    managed_span,
    read_note_file,
    split_entries,
)

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ENTRY_TICKET = re.compile(r"### (T\d{2,3}) · ")


def _heading(rest: str) -> str:
    bold = _BOLD.match(rest)
    return bold[1] if bold else rest.strip()


def progress_problems(repo: Path, home: NotesHome) -> list[str]:
    """Each way ``PROGRESS.md``'s entries break the layout, naming the entry."""
    text = read_note_file(repo, home.progress)
    if text is None or not has_marker(text):
        return []
    lines = text.splitlines(keepends=True)
    try:
        first, last = managed_span(lines, home.progress)
    except NotesError as exc:
        return [str(exc)]
    _, entries = split_entries(lines[first + 1 : last])
    found: list[str] = []
    if len(entries) > RECENT:
        oldest = entries[-1].splitlines()[0]
        found.append(
            f"{home.progress} has {len(entries)} entries, at most {RECENT}; "
            f"the oldest is {oldest!r}"
        )
    for entry in entries:
        heading, _, body = entry.partition("\n")
        heading = heading.rstrip("\r")
        if (words := len(body.split())) > MAX_SUMMARY_WORDS:
            found.append(
                f"{home.progress}: {heading!r} has {words} words, at most {MAX_SUMMARY_WORDS}"
            )
        if not (match := _ENTRY_TICKET.match(heading)):
            found.append(f"{home.progress}: {heading!r} names no ticket")
        elif not (repo / home.progress_dir / f"{match[1]}.md").is_file():
            found.append(f"{home.progress}: {heading!r} has no {home.progress_dir}/{match[1]}.md")
    return found


def notes_problems(repo: Path, home: NotesHome) -> list[str]:
    """Each problem in the notes files, ``PROGRESS.md``'s first."""
    return progress_problems(repo, home) + _decision_problems(repo, home)


def _decision_problems(repo: Path, home: NotesHome) -> list[str]:
    """Each way the index and the area files disagree, first problem first."""
    index_file = repo / home.decisions
    if not index_file.is_file():
        return []
    index: list[tuple[int, str, str]] = []
    for line in index_file.read_text(encoding="utf-8", errors="replace").splitlines():
        if match := INDEX_LINE.fullmatch(line.strip()):
            index.append((int(match[1]), match[2], match[3].strip()))
    if not index:
        return []
    entries: dict[int, tuple[str, str]] = {}
    entry_counts: Counter[int] = Counter()
    for path in sorted((repo / home.decisions_dir).glob("*.md")):
        name = f"{home.decisions_dir}/{path.name}"
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if match := ENTRY_LINE.match(line):
                number = int(match[1])
                entry_counts[number] += 1
                entries.setdefault(number, (_heading(match[2]), name))

    found: list[str] = []
    index_counts = Counter(number for number, _, _ in index)
    found += [
        f"{home.decisions}: {n} is listed {c} times" for n, c in index_counts.items() if c > 1
    ]
    found += [
        f"{home.decisions_dir}: {n} has {c} entries" for n, c in entry_counts.items() if c > 1
    ]
    expected = set(range(1, max(index_counts) + 1))
    found += [f"{home.decisions}: {n} is missing" for n in sorted(expected - set(index_counts))]
    found += [
        f"{entries[n][1]}: {n} is not in {home.decisions}"
        for n in sorted(set(entries) - set(index_counts))
    ]
    for number, title, name in index:
        if number not in entries:
            found.append(f"{home.decisions}: {number} has no entry in {home.decisions_dir}/")
            continue
        heading, actual = entries[number]
        if name != actual:
            found.append(f"{home.decisions}: {number} points to {name}, but it is in {actual}")
        if title != heading:
            found.append(f"{home.decisions}: {number} title {title!r} != heading {heading!r}")
    return found

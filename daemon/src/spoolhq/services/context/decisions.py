"""Reading the repository's notes, with ``DECISIONS.md`` as a full log or as an index.

A full log (the usual layout) is returned as it is; the renderer keeps its newest lines.
An index (``NNN · title · docs/decisions/<area>.md`` lines, SpoolHQ's own layout) is
expanded: the newest ``count`` numbers are loaded in full from their area files, in
number order. The repository is untrusted: no symlink is followed, each file is read
up to ``MAX_READ_BYTES``, and an area path is read only when it is relative, has no
``..`` or drive, and neither it nor any folder on the way to it is a symlink. A skipped
or capped note file adds a line to ``RepoDocs.notes``. A decision that can't be loaded
keeps its index line, and one warning is logged.

``PROGRESS.md`` and ``DECISIONS.md`` are SpoolHQ's, from its ``NotesHome``. When that is
its own folder, the repo's own ``DECISIONS.md`` is read too, always as a full log.
"""

import logging
import re
from collections.abc import Collection
from pathlib import Path, PurePosixPath, PureWindowsPath

from spoolhq.core.repo_files import MAX_READ_BYTES, read_repo_text
from spoolhq.services.context.model import RepoDocs
from spoolhq.services.notes import ROOT, NotesHome

logger = logging.getLogger(__name__)

_INDEX_LINE = re.compile(r"(\d+) · (.*) · ([^·]+\.md)")
_ENTRY_START = re.compile(r"(\d+)\. ")


def read_repo_docs(
    repo: Path, decisions_count: int, home: NotesHome = ROOT, *, skip: Collection[str] = ()
) -> RepoDocs:
    """``CLAUDE.md`` and the notes from ``repo`` (``None`` if missing or a symlink). A file in
    ``skip`` (repo-relative) isn't read, and a note says that the ticket changes it."""
    notes: list[str] = []
    claude_md, progress_md, decisions = (
        _read(repo, name, notes, skip) for name in ("CLAUDE.md", home.progress, home.decisions)
    )
    expanded = expand_index(repo, decisions, decisions_count, skip) if decisions else None
    if decisions and expanded is not None:
        areas = {_normal(m[3]) for m in map(_index_match, decisions.splitlines()) if m}
        notes += [f"{home.decisions}: {_left_out(area)}" for area in sorted(areas & {*skip})]
    return RepoDocs(
        claude_md=claude_md,
        progress_md=progress_md,
        decisions_md=expanded if expanded is not None else decisions,
        decisions_selected=expanded is not None,
        repo_decisions_md=_read(repo, ROOT.decisions, notes, skip) if home.own else None,
        repo_progress=home.own and _inside(repo, ROOT.progress) is not None,
        notes=tuple(notes),
        home=home,
    )


def _left_out(name: str) -> str:
    return f"[left out: this ticket changes {name}]"


def _normal(rel: str) -> str:
    """``rel`` as git names it: without ``./`` or doubled slashes."""
    return PurePosixPath(rel).as_posix()


def _index_match(line: str) -> re.Match[str] | None:
    return _INDEX_LINE.fullmatch(line.strip())


def _read(repo: Path, name: str, notes: list[str], skip: Collection[str]) -> str | None:
    """``repo / name`` through ``read_repo_text``; a skip or a cut appends ``name: [note]``."""
    path = repo / name
    if name in skip:
        notes.append(f"{name}: {_left_out(name)}")
        return None
    if path.is_symlink() or any((repo / p).is_symlink() for p in PurePosixPath(name).parents):
        notes.append(f"{name}: [skipped: {name} is a symlink in the repository]")
        return None
    text = read_repo_text(path)
    if text is not None and path.stat().st_size > MAX_READ_BYTES:
        notes.append(f"{name}: [trimmed: kept the first {MAX_READ_BYTES:,} bytes]")
    return text


def expand_index(repo: Path, text: str, count: int, skip: Collection[str] = ()) -> str | None:
    """The newest ``count`` decisions in full, or ``None`` if ``text`` is not an index. An
    entry in a ``skip`` file keeps its index line."""
    index = sorted(
        (int(match[1]), line, match[3])
        for line in text.splitlines()
        if (match := _index_match(line))
    )
    if not index:
        return None
    files: dict[str, dict[int, str] | None] = {}
    entries: list[str] = []
    missing: list[str] = []
    for number, line, rel in index[-count:]:
        if rel not in files:
            files[rel] = None if _normal(rel) in skip else _area_entries(repo, rel)
        area = files[rel]
        entry = area.get(number) if area is not None else None
        if entry is None:
            missing.append(f"{number} ({rel})")
        entries.append(entry if entry is not None else line.strip())
    if missing:
        logger.warning(
            "DECISIONS.md: kept the index line for decisions whose entry couldn't be read: %s",
            ", ".join(missing),
        )
    return "\n".join(entries) + "\n"


def _area_entries(repo: Path, rel: str) -> dict[int, str] | None:
    """Entries by number: a ``N. `` line and its indented continuation lines."""
    path = _inside(repo, rel)
    if path is None:
        return None
    entries: dict[int, list[str]] = {}
    current: list[str] | None = None
    text = read_repo_text(path)
    if text is None:
        return None
    for line in text.splitlines():
        if match := _ENTRY_START.match(line):
            number = int(match[1])
            current = None if number in entries else entries.setdefault(number, [line])
        elif current is not None and line[:1].isspace() and line.strip():
            current.append(line)
        else:
            current = None
    return {number: "\n".join(lines) for number, lines in entries.items()}


def _inside(repo: Path, rel: str) -> Path | None:
    """``repo / rel`` if it is a file inside ``repo`` reached through no symlink; ``None``
    for anything else."""
    forms = (PurePosixPath(rel), PureWindowsPath(rel))
    if any(form.is_absolute() or form.drive or ".." in form.parts for form in forms):
        return None
    path = repo
    for part in Path(rel).parts:
        path = path / part
        if path.is_symlink():
            return None
    return path if path.is_file() else None

"""The evidence inventory: concrete values from this project that the planner can anchor
"Done when" items to.

Sources, most useful first: the sample data, then, for a repo SpoolHQ did not generate (no
template) with a test command, the literal-bearing assertions in its own test files. The
sample data is the declared folder (``context.sample_data_dir``) or, without one, the
committed data files in the top-level folders that the spec names with a slash. The spec's
worked examples already reach the planner through ``CONTEXT.md``. Only these files are read,
and links are never followed out of them. Every value here is untrusted; the prompt escapes
it. An empty inventory is valid.
"""

import csv
import json
import math
import os
import re
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from spoolhq.core.globs import glob_matches
from spoolhq.services.git import GitError, run_git
from spoolhq.services.planner.criteria import has_literal
from spoolhq.services.projects import Project

PART = "### "
SAMPLE = 3
"""Records shown from each end of a file."""
MAX_FILES = 50
MAX_TEST_FILES = 300
MAX_BYTES = 5_000_000
MAX_LINE = 240
MAX_FOLDERS = 3
"""Folders used because the spec names them."""
MAX_EXTREMES = 4_000
"""Characters for one file's smallest and largest values, so that others still fit."""
DATA_SUFFIXES = (".csv", ".tsv", ".json", ".jsonl")
MAX_ASSERTS = 40
"""Assertion lines kept from one test file."""
_ASSERT_RE = re.compile(r"\b(?:assert\w*|expect|toBe|toEqual|should|equal)\b", re.IGNORECASE)
_NOTE = "[trimmed: kept the first {kept} of {total} evidence sources; left out: {names}]"


class Source(NamedTuple):
    """One part of the inventory."""

    name: str
    text: str


class DataFolder(NamedTuple):
    """A folder of sample data."""

    root: str
    """Repo-relative, without a slash at the end."""
    files: tuple[Path, ...]
    """At most ``MAX_FILES``, sorted."""
    total: int
    """How many data files it has."""


class DataFile(NamedTuple):
    path: Path
    rows: int | None
    """Of a CSV or TSV file, without the header."""


class Samples(NamedTuple):
    sources: list[Source]
    files: dict[str, DataFile]
    """Repo-relative path → each data file that could be read."""


_Stamp = tuple[tuple[str, int, int], ...]
_samples: dict[Path, tuple[_Stamp, Samples]] = {}
"""The sample data per folder, with the paths, mtimes and sizes it was read at."""
_BLANKS = {"", "-", "na", "n/a", "nan", "null", "none"}


def _short(text: str) -> str:
    """One line of at most ``MAX_LINE`` characters, keeping its leading indent."""
    indent = text[: len(text) - len(text.lstrip(" "))]
    text = indent + " ".join(text.split())
    return text if len(text) <= MAX_LINE else text[: MAX_LINE - 1] + "…"


def _ends(items: list[Any]) -> list[Any]:
    return items if len(items) <= 2 * SAMPLE else [*items[:SAMPLE], "…", *items[-SAMPLE:]]


def _json(value: Any) -> str:
    return value if value == "…" else json.dumps(value, ensure_ascii=False)


def _table(name: str, text: str) -> list[list[str]] | None:
    """The rows of a CSV or TSV file, the header first; None for any other file."""
    suffix = Path(name).suffix.lower()
    if suffix not in (".csv", ".tsv"):
        return None
    delimiter = "\t" if suffix == ".tsv" else ","
    try:
        return [row for row in csv.reader(text.splitlines(), delimiter=delimiter) if row]
    except csv.Error:
        return None


def _extremes(rows: list[list[str]]) -> Iterator[str]:
    """The smallest and the largest value of each numeric column, each with its whole row."""
    for column, header in enumerate(rows[0]):
        found: list[tuple[float, list[str]]] = []
        for row in rows[1:]:
            cell = row[column].strip() if column < len(row) else ""
            if cell.casefold() in _BLANKS:
                continue
            try:
                value = float(cell)
            except ValueError:
                value = math.nan
            if not math.isfinite(value):
                break
            found.append((value, row))
        else:
            if found:
                for word, (_, row) in (
                    ("smallest", min(found, key=lambda pair: pair[0])),
                    ("largest", max(found, key=lambda pair: pair[0])),
                ):
                    yield f"- {word} {header}: {row[column].strip()} in: {', '.join(row)}"


def _describe(name: str, text: str, rows: list[list[str]] | None) -> list[str]:
    """Header and sample lines for one data file, by its extension. ``rows`` are a table's."""
    suffix = Path(name).suffix.lower()
    if rows is not None:
        if not rows:
            return ["- empty"]
        records = [", ".join(row) for row in rows[1:]]
        lines = [f"- headers: {', '.join(rows[0])}", f"- rows: {len(records):,}"]
        lines += [f"  - {r}" for r in _ends(records)]
        size = 0
        for line in map(_short, _extremes(rows)):
            size += len(line) + 1
            if size > MAX_EXTREMES:
                return [*lines, "- the other numeric columns are left out"]
            lines.append(line)
        return lines
    if suffix in (".jsonl", ".ndjson"):
        entries = [line for line in text.splitlines() if line.strip()]
        return [f"- records: {len(entries):,}"] + [f"  - {r}" for r in _ends(entries)]
    if suffix == ".json":
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            return ["- not valid JSON"]
        if isinstance(data, list):
            keys = sorted(data[0]) if data and isinstance(data[0], dict) else []
            head = [f"- keys of the first record: {', '.join(keys)}"] if keys else []
            body = [f"  - {_json(r)}" for r in _ends(data)]
            return [*head, f"- records: {len(data):,}", *body]
        if isinstance(data, dict):
            top = list(map(str, data))
            pairs = [{k: v} for k, v in data.items()]
            body = [f"  - {_json(p)}" for p in _ends(pairs)]
            return [f"- top-level keys: {', '.join(top)}", *body]
        return [f"- value: {_json(data)}"]
    lines = text.splitlines()
    return [f"- lines: {len(lines):,}"] + [f"  - {line}" for line in _ends(lines)]


def _read(path: Path, base: Path) -> str | None:
    """The file's text, or None if it is outside ``base``, too big, binary or unreadable."""
    try:
        real = Path(os.path.realpath(path))  # resolve() raises for a link to itself
        if not real.is_relative_to(base) or path.stat().st_size > MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None


def _stamp(files: list[Path]) -> _Stamp:
    stamps = []
    for path in files:
        try:
            info = path.stat()
        except OSError:
            stamps.append((str(path), -1, -1))
        else:
            stamps.append((str(path), info.st_mtime_ns, info.st_size))
    return tuple(stamps)


def _declared_folder(repo: Path, folder: str) -> list[DataFolder]:
    base = (repo / folder).resolve()
    if not base.is_relative_to(repo.resolve()) or not base.is_dir():
        return []
    files = sorted(p for p in base.rglob("*") if p.is_file())
    total = sum(p.suffix.lower() in DATA_SUFFIXES for p in files)
    return [DataFolder(folder.strip("/"), tuple(files[:MAX_FILES]), total)]


def _named_folders(settings: Project, spec: str) -> list[DataFolder]:
    """The top-level folders that ``spec`` names with a slash (``data/``) and that hold data
    files on the default branch, in the order it names them. Links count as no files."""
    args = ["ls-tree", "-r", "-z", "--full-tree", f"refs/heads/{settings.default_branch}"]
    try:
        listed = run_git(args, settings.repo_path).check().stdout.split("\0")
    except GitError:
        return []
    folders: dict[str, list[str]] = {}
    for line in listed:
        info, _, path = line.partition("\t")
        top, slash, _ = path.partition("/")
        if slash and info.startswith("100") and path.lower().endswith(DATA_SUFFIXES):
            folders.setdefault(top, []).append(path)
    named = {
        found.start(): top
        for top in folders
        if (found := re.search(rf"(?<![\w./\\-])(?:\./)?{re.escape(top)}/", spec))
    }
    repo = settings.repo_path.resolve()
    result = []
    for top in [named[start] for start in sorted(named)][:MAX_FOLDERS]:
        # Committed as a file, but replaced by a link since.
        files = [repo / path for path in sorted(folders[top])]
        files = [p for p in files if not p.is_symlink() and os.path.realpath(p) == str(p)]
        result.append(DataFolder(top, tuple(files[:MAX_FILES]), len(files)))
    return result


def _folders(settings: Project, spec: str | None) -> list[DataFolder]:
    if folder := settings.context.sample_data_dir:
        return _declared_folder(settings.repo_path, folder)
    return _named_folders(settings, spec) if spec else []


def sample_data(settings: Project, spec: str | None) -> Samples:
    """The sample data's sources and files; each folder is read again only when one of its
    files is added, removed or changes mtime or size."""
    sources: list[Source] = []
    files: dict[str, DataFile] = {}
    for folder in _folders(settings, spec):
        base = (settings.repo_path / folder.root).resolve()
        stamp = (("", folder.total, 0), *_stamp(list(folder.files)))
        cached = _samples.get(base)
        if cached is None or cached[0] != stamp:
            cached = _samples[base] = (stamp, _read_samples(base, folder))
        sources += cached[1].sources
        files |= cached[1].files
    return Samples(sources, files)


def _read_samples(base: Path, folder: DataFolder) -> Samples:
    sources: list[Source] = []
    files: dict[str, DataFile] = {}
    for path in folder.files:
        name = path.relative_to(base).as_posix()
        label = f"{folder.root}/{name}"
        text = _read(path, base)
        if text is None:
            lines = ["- not read: binary, too large or outside the folder"]
        else:
            rows = _table(name, text)
            lines = _describe(name, text, rows)
            if name.lower().endswith(DATA_SUFFIXES):
                files[label] = DataFile(path, max(0, len(rows) - 1) if rows is not None else None)
        body = "\n".join([f"{PART}Sample data: {label}", *map(_short, lines)])
        sources.append(Source(label, body))
    if folder.total:
        count = sum(file.rows or 0 for file in files.values())
        lines = [f"- data files: {folder.total:,}", f"- rows in all CSV and TSV files: {count:,}"]
        if folder.total > len(files):
            lines[1] += f" (of the {len(files):,} files that were read)"
        body = "\n".join([f"{PART}Totals of the sample data: {folder.root}", *lines])
        sources.insert(0, Source(f"{folder.root} totals", body))
    return Samples(sources, files)


def _test_parts(settings: Project) -> Iterator[Source]:
    repo = settings.repo_path
    try:
        listed = run_git(["ls-files", "-z"], repo).check().stdout.split("\0")
    except GitError:
        return
    globs = settings.gates.test_paths
    tests = sorted(f for f in listed if f and any(glob_matches(g, f) for g in globs))
    root = repo.resolve()
    for name in tests[:MAX_TEST_FILES]:
        text = _read(repo / name, root)
        if text is None:
            continue
        found = [
            f"- {number}: {_short(line.strip())}"
            for number, line in enumerate(text.splitlines(), 1)
            if _ASSERT_RE.search(line) and has_literal(line)
        ][:MAX_ASSERTS]
        if found:
            body = "\n".join([f"{PART}Asserted in tests: {name}", *found])
            yield Source(name, body)


def sample_identifiers(settings: Project, spec: str | None = None) -> Source | None:
    """The names the sample data gives things: its folder and file names (``north``,
    ``2024``), for the authoring pass to fetch or create state by. None without
    sample data."""
    # shortcut: names come from paths only, not id columns; add those if a project needs it.
    names: set[str] = set()
    for folder in _folders(settings, spec):
        base = (settings.repo_path / folder.root).resolve()
        for file in folder.files:
            path = PurePosixPath(file.relative_to(base).as_posix())
            names.update([*path.parent.parts, path.stem])
    if not names:
        return None
    text = f"{PART}Identifiers in the sample data (its folder and file names)"
    return Source("sample identifiers", f"{text}\n- {', '.join(sorted(names))}")


def collect_evidence(settings: Project, spec: str | None = None) -> list[Source]:
    """The inventory's sources, most useful first; may be empty. ``spec`` names the data
    folders of a project that declares none."""
    parts = sample_data(settings, spec).sources
    if settings.template is None and settings.commands.test:
        parts += _test_parts(settings)
    return parts


def trim_evidence(parts: list[Source], chars: int) -> tuple[str, str | None]:
    """The parts that fit in ``chars``, dropping the least useful (last) first, and a note
    naming what was left out (None when nothing was)."""
    kept: list[str] = []
    size = 0
    for part in parts:
        if size + len(part.text) + 2 > chars:
            break
        kept.append(part.text)
        size += len(part.text) + 2
    if len(kept) == len(parts):
        return "\n\n".join(kept), None
    names = ", ".join(part.name for part in parts[len(kept) :])
    note = _NOTE.format(kept=len(kept), total=len(parts), names=names)
    return "\n\n".join(kept), _short(note)

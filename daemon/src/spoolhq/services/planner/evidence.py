"""The evidence inventory: concrete values from this project that the planner can anchor
"Done when" items to.

Sources, most useful first: the declared sample data (``context.sample_data_dir``),
then, for a repo SpoolHQ did not generate (no template) with a test command, the
literal-bearing assertions in its own test files. The spec's worked examples already
reach the planner through ``CONTEXT.md``. Nothing is guessed: no declared folder means no
sample data. Only files inside the declared folder and the repo's tracked test files are
read. Every value here is untrusted; the prompt escapes it. An empty inventory is valid.
"""

import csv
import json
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
MAX_ASSERTS = 40
"""Assertion lines kept from one test file."""
_ASSERT_RE = re.compile(r"\b(?:assert\w*|expect|toBe|toEqual|should|equal)\b", re.IGNORECASE)
_NOTE = "[trimmed: kept the first {kept} of {total} evidence sources; left out: {names}]"


class Source(NamedTuple):
    """One part of the inventory."""

    name: str
    text: str


_Stamp = tuple[tuple[str, int, int], ...]
_samples: dict[Path, tuple[_Stamp, list[Source]]] = {}
"""The sample-data sources per folder, with the paths, mtimes and sizes they were read at."""


def _short(text: str) -> str:
    """One line of at most ``MAX_LINE`` characters, keeping its leading indent."""
    indent = text[: len(text) - len(text.lstrip(" "))]
    text = indent + " ".join(text.split())
    return text if len(text) <= MAX_LINE else text[: MAX_LINE - 1] + "…"


def _ends(items: list[Any]) -> list[Any]:
    return items if len(items) <= 2 * SAMPLE else [*items[:SAMPLE], "…", *items[-SAMPLE:]]


def _json(value: Any) -> str:
    return value if value == "…" else json.dumps(value, ensure_ascii=False)


def _describe(name: str, text: str) -> list[str]:
    """Header and sample lines for one data file, by its extension."""
    suffix = Path(name).suffix.lower()
    if suffix in (".csv", ".tsv"):
        delimiter = "\t" if suffix == ".tsv" else ","
        rows = [row for row in csv.reader(text.splitlines(), delimiter=delimiter) if row]
        if not rows:
            return ["- empty"]
        records = [", ".join(row) for row in rows[1:]]
        lines = [f"- headers: {', '.join(rows[0])}", f"- rows: {len(records):,}"]
        return lines + [f"  - {r}" for r in _ends(records)]
    if suffix in (".jsonl", ".ndjson"):
        entries = [line for line in text.splitlines() if line.strip()]
        return [f"- records: {len(entries):,}"] + [f"  - {r}" for r in _ends(entries)]
    if suffix == ".json":
        try:
            data = json.loads(text)
        except ValueError:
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
        if not path.resolve().is_relative_to(base) or path.stat().st_size > MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8")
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


def _sample_parts(repo: Path, folder: str) -> list[Source]:
    """The sources for the files in ``folder``, re-read only when a file is added,
    removed or changes mtime or size."""
    base = (repo / folder).resolve()
    if not base.is_relative_to(repo.resolve()) or not base.is_dir():
        return []
    files = sorted(p for p in base.rglob("*") if p.is_file())[:MAX_FILES]
    stamp = _stamp(files)
    cached = _samples.get(base)
    if cached is None or cached[0] != stamp:
        cached = _samples[base] = (stamp, list(_read_samples(base, folder.strip("/"), files)))
    return cached[1]


def _read_samples(base: Path, root: str, files: list[Path]) -> Iterator[Source]:
    for path in files:
        name = path.relative_to(base).as_posix()
        label = f"{root}/{name}"
        text = _read(path, base)
        lines = (
            ["- not read: binary, too large or outside the folder"]
            if text is None
            else _describe(name, text)
        )
        body = "\n".join([f"{PART}Sample data: {label}", *map(_short, lines)])
        yield Source(label, body)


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


def sample_identifiers(settings: Project) -> Source | None:
    """The names the sample data gives things: its folder and file names (``rev1``,
    ``Bracket``), for the authoring pass to fetch or create state by. None without
    sample data."""
    # shortcut: names come from paths only, not id columns; add those if a project needs it.
    folder = (settings.context.sample_data_dir or "").strip("/")
    names: set[str] = set()
    for part in _sample_parts(settings.repo_path, folder) if folder else []:
        path = PurePosixPath(part.name).relative_to(folder)
        names.update([*path.parent.parts, path.stem])
    if not names:
        return None
    text = f"{PART}Identifiers in the sample data (its folder and file names)"
    return Source("sample identifiers", f"{text}\n- {', '.join(sorted(names))}")


def collect_evidence(settings: Project) -> list[Source]:
    """The inventory's sources, most useful first; may be empty."""
    parts: list[Source] = []
    if folder := settings.context.sample_data_dir:
        parts += _sample_parts(settings.repo_path, folder)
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

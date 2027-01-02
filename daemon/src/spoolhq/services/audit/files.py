"""How many files and lines there are, and which files are too long."""

from collections import defaultdict
from pathlib import PurePosixPath

from spoolhq.services.audit.look import MAX_FILE_BYTES, Look, Measured
from spoolhq.services.audit.model import Count, finding
from spoolhq.services.gates import (
    DEFAULT_EXEMPT,
    DEFAULT_TEST_PATHS,
    count_lines,
    is_exempt,
    is_under,
    rust_tests,
)
from spoolhq.services.projects import PLAN_DIR, Project

VENDORED = {"node_modules", "bower_components", "vendor", "third_party", ".venv", "venv"}
"""The folders, anywhere, whose files somebody else wrote."""
TEST_PATHS = (*DEFAULT_TEST_PATHS, "**/test/**", "**/__tests__/**", "**/spec/**", "**/*_test.*")
MAX_ROWS = 30
OTHER = "(other)"


def is_own(path: str) -> bool:
    """Not a lockfile, minified or vendored."""
    return not is_exempt(path, DEFAULT_EXEMPT) and not VENDORED & set(path.split("/")[:-1])


def is_test(path: str, settings: Project) -> bool:
    return is_exempt(path, (*TEST_PATHS, *settings.gates.test_paths))


def _table(counts: dict[str, Count]) -> dict[str, Count]:
    rows = sorted(counts.items(), key=lambda row: (-row[1].lines, -row[1].files, row[0]))
    table = dict(rows[:MAX_ROWS])
    if rest := [count for _, count in rows[MAX_ROWS:]]:
        table[OTHER] = Count(files=sum(c.files for c in rest), lines=sum(c.lines for c in rest))
    return table


def measure_files(look: Look) -> Measured:
    gates = look.settings.gates
    limit, total, found = gates.max_file_lines, Count(), []
    ours = (gates.acceptance_dir, PLAN_DIR)  # SpoolHQ writes these, nobody splits them
    endings: dict[str, Count] = defaultdict(Count)
    folders: dict[str, Count] = defaultdict(Count)
    has_tests = False
    for file, content in look.read():
        if not is_own(file.path):
            continue
        lines = count_lines(content) or 0
        ending = PurePosixPath(file.path).suffix.lower() or "(none)"
        top = file.path.partition("/")[0] if "/" in file.path else "."
        for count in (total, endings[ending], folders[top]):
            count.files, count.lines = count.files + 1, count.lines + lines
        if is_test(file.path, look.settings):
            has_tests = True
        elif ending == ".rs" and not has_tests:  # Rust's tests are in the files they test
            has_tests = bool(rust_tests(content.decode("utf-8", "replace")))
        exempt = is_exempt(file.path, gates.max_file_lines_exempt) or is_under(file.path, ours)
        if limit and lines > limit and not exempt:
            text = f"{lines} lines, over the limit of {limit}"
            found.append(finding("long_file", file.path, "lines", text, number=lines))
    look.has_tests = has_tests
    large = sum(file.size > MAX_FILE_BYTES for file in look.files)
    return Measured(
        found,
        {
            "files": total.files,
            "lines": total.lines,
            "too_long": len(found),
            **({"not_read": large} if large else {}),
        },
        {"endings": _table(endings), "folders": _table(folders)},
    )

"""The test guard: a ticket may not delete, remove, skip or focus tests, or lower coverage.

Test files match ``gates.test_paths``. A Python file that parses before and after is read
with ``ast``: fewer ``test_`` functions (module level or in classes) or more skip markers
fail. Anything else (JS/TS, or Python that doesn't parse) gets the textual heuristic:
tests found by name (``def test…``, a named ``it(``/``test(``) and markers on added lines.
A file matching one of the ticket's ``allow_deletions`` globs is exempt from all of it;
nothing else is. A "Done when" item naming the file or test only changes the message: it
says the removal looks intended and must be declared in ``allow_deletions``. The caller
reads the changes from git (``FileChange``), so this package stays git-free.
See ``docs/gates.md#test-guard``.
"""

import ast
import re
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from spoolhq.core.globs import glob_matches
from spoolhq.services.gates.model import FileChange, GateName, GateResult, GateStatus
from spoolhq.services.gates.size import is_exempt

TEST_GUARD: GateName = "test_guard"
DEFAULT_TEST_PATHS = ("**/tests/**", "**/test_*.py", "**/*_test.py", "**/*.test.*", "**/*.spec.*")
COVERAGE_DROP = 0.5
"""How many points below main's total a ticket's total may fall."""
# The most specific first: the first marker found on a line is the one reported.
MARKERS = (
    "pytest.mark.skipif",
    "pytest.mark.skip",
    "pytest.skip(",
    "unittest.skip",
    "unittest.expectedFailure",
    "xfail",
    "xdescribe(",
    "xit(",
    ".skip(",
    ".only(",
)
# Python markers by the last two parts of their dotted name (``@mark.skip`` counts too);
# a renamed import (``import pytest as pt``) is not followed.
PY_MARKERS = {
    ("mark", "skip"): "pytest.mark.skip",
    ("mark", "skipif"): "pytest.mark.skipif",
    ("mark", "xfail"): "pytest.mark.xfail",
    ("pytest", "skip"): "pytest.skip(",
    ("unittest", "skip"): "unittest.skip",
    ("unittest", "skipIf"): "unittest.skipIf",
    ("unittest", "skipUnless"): "unittest.skipUnless",
    ("unittest", "expectedFailure"): "unittest.expectedFailure",
}
# Decorators imported by name (``from unittest import skip``).
PY_BARE_MARKERS = {"skip", "skipIf", "skipUnless", "expectedFailure", "xfail"}
HINT = "; add the file to the ticket's allow_deletions if this is intended"
INTENDED = (
    "; the ticket's Done when names it, so this looks intended, but it must be declared"
    " in the ticket's allow_deletions to be permitted"
)
JS_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
_PY_TEST = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test\w*)[ \t]*\(", re.MULTILINE)
_JS_TEST = re.compile(r"""\b(?:it|test)(?:\.\w+)*\s*\(\s*(["'`])(.+?)\1""")


@dataclass(frozen=True)
class Coverage:
    """The ticket's total, main's stored one, why the comparison is skipped, and a
    problem that fails the guard (a missing report once main has a total)."""

    total: float | None = None
    stored: float | None = None
    note: str = ""
    problem: str = ""


def _tests(path: str, text: str) -> list[tuple[int, str]]:
    """Each test defined in ``text`` as (line number, name)."""
    if path.endswith(".py"):
        found = ((m.start(), m.group(1)) for m in _PY_TEST.finditer(text))
    elif path.endswith(JS_SUFFIXES):
        found = ((m.start(), m.group(2)) for m in _JS_TEST.finditer(text))
    else:
        return []
    return [(text.count("\n", 0, start) + 1, name) for start, name in found]


def _named(name: str, done_when: Sequence[str]) -> bool:
    pattern = re.compile(rf"(?<![\w/]){re.escape(name)}(?![\w/])")
    return any(pattern.search(item) for item in done_when)


def _hint(names: Iterable[str], done_when: Sequence[str]) -> str:
    """The message's ending: ``Done when`` naming any of ``names`` never exempts, but it
    means a person meant it, so point them at ``allow_deletions`` as the only route."""
    return INTENDED if any(_named(name, done_when) for name in names) else HINT


def _test_at(tests: list[tuple[int, str]], line: int) -> str | None:
    """The test a marker on ``line`` belongs to: on that line, a few lines below it (a
    decorator), else the nearest one above."""
    below = [name for number, name in tests if line <= number <= line + 3]
    above = [name for number, name in tests if number < line]
    return below[0] if below else above[-1] if above else None


def _text(data: bytes | None) -> str:
    return "" if data is None else data.decode("utf-8", errors="replace")


def _parse(text: str) -> ast.Module | None:
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError):
        return None


def _py_tests(body: list[ast.stmt]) -> list[str]:
    """The ``test_`` functions at this level and in classes, at any depth."""
    names: list[str] = []
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            names += [node.name] if node.name.startswith("test_") else []
        elif isinstance(node, ast.ClassDef):
            names += _py_tests(node.body)
    return names


def _last_two(node: ast.Attribute) -> tuple[str, str]:
    inner = node.value
    prefix = (
        inner.id
        if isinstance(inner, ast.Name)
        else inner.attr
        if isinstance(inner, ast.Attribute)
        else ""
    )
    return prefix, node.attr


def _py_markers(tree: ast.Module) -> list[tuple[int, str]]:
    """Each skip or xfail marker in ``tree`` as (line number, label)."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and _last_two(node) in PY_MARKERS:
            found.append((node.lineno, PY_MARKERS[_last_two(node)]))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            for decorator in node.decorator_list:
                target = decorator.func if isinstance(decorator, ast.Call) else decorator
                if isinstance(target, ast.Name) and target.id in PY_BARE_MARKERS:
                    found.append((decorator.lineno, target.id))
    return found


def _python_problems(
    path: str,
    old_path: str,
    before: ast.Module,
    after: ast.Module,
    after_text: str,
    added_lines: set[int],
    done_when: Sequence[str],
) -> list[str]:
    """Fewer ``test_`` functions (counted, so a rename passes) or more skip markers."""
    problems: list[str] = []
    old_tests, new_tests = _py_tests(before.body), _py_tests(after.body)
    gone = Counter(old_tests) - Counter(new_tests)
    files = (old_path, path)
    if len(new_tests) < len(old_tests):
        problems.append(
            f"Removed tests in {old_path}: {len(old_tests)} test functions before,"
            f" {len(new_tests)} after (no longer found: {', '.join(sorted(gone))})"
            f"{_hint((*files, *gone), done_when)}"
        )
    old_markers = Counter(label for _, label in _py_markers(before))
    markers = _py_markers(after)
    tests = _tests(path, after_text)
    for label in sorted(set(Counter(label for _, label in markers) - old_markers)):
        lines = sorted(line for line, found in markers if found == label)
        # The new ones are on added lines; if git paired them oddly, report them all.
        for line in [line for line in lines if line in added_lines] or lines:
            test = _test_at(tests, line)
            where = f" ({test})" if test else ""
            hint = _hint((*files, *([test] if test else [])), done_when)
            problems.append(f"Added {label} in {path}:{line}{where}{hint}")
    return problems


def _file_problems(
    worktree: Path,
    change: FileChange,
    test_paths: Sequence[str],
    done_when: Sequence[str],
    allow_deletions: Sequence[str],
) -> list[str]:
    old_path = change.old_path or change.path
    was_test, is_test = is_exempt(old_path, test_paths), is_exempt(change.path, test_paths)
    if not (was_test or is_test):
        return []
    if any(glob_matches(glob, p) for glob in allow_deletions for p in {old_path, change.path}):
        return []
    before_text = _text(change.before)
    before = Counter(name for _, name in _tests(old_path, before_text))
    if change.deleted:
        if not was_test:
            return []
        if _named(old_path, done_when) or any(_named(name, done_when) for name in before):
            return [f"Deleted test file {change.path}{INTENDED}"]
        return [
            f"Deleted test file {change.path}; add it to the ticket's allow_deletions"
            " if this removal is intended"
        ]
    target = worktree / change.path
    after_text = "" if target.is_symlink() or not target.is_file() else _text(target.read_bytes())
    if is_test and change.path.endswith(".py") and change.before is not None:
        old_tree, new_tree = _parse(before_text), _parse(after_text)
        if old_tree is not None and new_tree is not None:
            added_lines = {line for line, _ in change.added}
            return _python_problems(
                change.path, old_path, old_tree, new_tree, after_text, added_lines, done_when
            )
    # The textual heuristic: JS/TS, a new file, or Python that doesn't parse on either side.
    tests = _tests(change.path, after_text)
    files = (old_path, change.path)
    problems = [
        f"Removed test {name} in {old_path}{_hint((*files, name), done_when)}"
        for name in before - Counter(name for _, name in tests)
    ]
    if is_test:
        for line, text in change.added:
            marker = next((m for m in MARKERS if m in text), None)
            if marker is None:
                continue
            test = _test_at(tests, line)
            where = f" ({test})" if test else ""
            hint = _hint((*files, *([test] if test else [])), done_when)
            problems.append(f"Added {marker} in {change.path}:{line}{where}{hint}")
    return problems


def check_tests(
    worktree: Path,
    changes: Iterable[FileChange],
    test_paths: Sequence[str],
    done_when: Sequence[str],
    coverage: Coverage,
    allow_deletions: Sequence[str] = (),
) -> GateResult:
    """Fail on a deleted test file, a removed test, an added skip or focus marker (none
    of them in a file an ``allow_deletions`` glob matches), or a coverage total more
    than ``COVERAGE_DROP`` points below main's."""
    start = time.monotonic()
    problems = [
        problem
        for change in changes
        for problem in _file_problems(worktree, change, test_paths, done_when, allow_deletions)
    ]
    if coverage.problem:
        problems.append(coverage.problem)
    notes = [coverage.note] if coverage.note else []
    if coverage.total is not None and coverage.stored is not None:
        if round(coverage.stored - coverage.total, 6) > COVERAGE_DROP:
            problems.append(f"Coverage fell from {coverage.stored:.1f}% to {coverage.total:.1f}%")
        else:
            notes.append(f"Coverage {coverage.total:.1f}% (main {coverage.stored:.1f}%)")
    lines = problems + notes
    return GateResult(
        name=TEST_GUARD,
        command="test guard",
        status=GateStatus.FAILED if problems else GateStatus.PASSED,
        exit_code=None,
        duration_s=time.monotonic() - start,
        excerpt="\n".join(lines),
        failing_tests=(),
        output_lines=len(lines),
        output_truncated=False,
        log_path=None,
    )

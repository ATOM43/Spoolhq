"""The test guard: a ticket may not delete, remove, skip or focus tests, or lower coverage.

Test files match ``gates.test_paths``. A Python file that parses before and after is read
with ``ast``: fewer ``test_`` functions (module level or in classes) or more skip markers
fail. Rust is read by ``rust_source``, in every ``.rs`` file: fewer tests or a new
``#[ignore]`` fail. Anything else (JS/TS, or Python that doesn't parse) gets the textual
heuristic: tests found by name (``def test…``, a named ``it(``/``test(``), of which JS/TS
may not have fewer, and markers on added lines. A test that moved to another changed file
isn't removed.
A file matching one of the ticket's ``allow_deletions`` globs is exempt from all of it;
nothing else is. A "Done when" item naming the file or test only changes the message: it
says the removal looks intended and must be declared in ``allow_deletions``. The caller
reads the changes from git (``FileChange``), so this package stays git-free.
See ``docs/gates.md#test-guard``.
"""

import ast
import re
import time
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from spoolhq.core.globs import glob_matches
from spoolhq.services.gates.coverage import Coverage
from spoolhq.services.gates.model import FileChange, GateName, GateResult, GateStatus
from spoolhq.services.gates.rust_source import rust_tests
from spoolhq.services.gates.size import is_exempt

TEST_GUARD: GateName = "test_guard"
DEFAULT_TEST_PATHS = ("**/tests/**", "**/test_*.py", "**/*_test.py", "**/*.test.*", "**/*.spec.*")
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
# The suffixes are limited in number, so a long ``it.it.it…`` stays linear.
_JS_TEST = re.compile(r"""\b(?:it|test)(?:\.\w+){0,8}\s*\(\s*(["'`])(.+?)\1""")
_JS_EACH = re.compile(r"\b(?:it|test)(?:\.\w+){0,8}\.each\b")
_JS_EACH_NAME = re.compile(r"""[)`]\s*\(\s*(["'`])(.+?)\1""")


def _js_tests(text: str) -> list[tuple[int, str]]:
    """Each named ``it``/``test`` as (offset, name). One with ``.each(…)("name")`` counts
    once, however many rows it has."""
    found = {m.start(): m.group(2) for m in _JS_TEST.finditer(text)}
    names = [(m.start(), m.group(2)) for m in _JS_EACH_NAME.finditer(text)]
    for each in _JS_EACH.finditer(text):
        at = bisect_right(names, (each.end(), ""))
        found[each.start()] = names[at][1] if at < len(names) else "each"
    return sorted(found.items())


def _tests(path: str, text: str) -> list[tuple[int, str]]:
    """Each test defined in ``text`` as (line number, name)."""
    if path.endswith(".rs"):
        return [(test.line, test.name) for test in rust_tests(text)]
    if path.endswith(".py"):
        found = [(m.start(), m.group(1)) for m in _PY_TEST.finditer(text)]
    elif path.endswith(JS_SUFFIXES):
        found = _js_tests(text)
    else:
        return []
    breaks = [m.start() for m in re.finditer("\n", text)]
    return [(bisect_right(breaks, start) + 1, name) for start, name in found]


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


def _python_markers(
    path: str,
    files: tuple[str, str],
    before: ast.Module,
    after: ast.Module,
    after_text: str,
    added_lines: set[int],
    done_when: Sequence[str],
) -> list[str]:
    """More skip markers of a kind than before."""
    problems: list[str] = []
    old_markers = Counter(label for _, label in _py_markers(before))
    markers = _py_markers(after)
    tests = _tests(path, after_text)
    for label in sorted(set(Counter(label for _, label in markers) - old_markers)):
        lines = sorted(line for line, found in markers if found == label)
        # The new ones are on added lines; if git paired them oddly, report them all.
        for line in [line for line in lines if line in added_lines] or lines:
            problems.append(_marker(label, path, line, _test_at(tests, line), files, done_when))
    return problems


def _marker(
    label: str,
    path: str,
    line: int,
    test: str | None,
    files: tuple[str, str],
    done_when: Sequence[str],
) -> str:
    where = f" ({test})" if test else ""
    hint = _hint((*files, *([test] if test else [])), done_when)
    return f"Added {label} in {path}:{line}{where}{hint}"


def _rust_markers(
    path: str, files: tuple[str, str], before: str, after: str, done_when: Sequence[str]
) -> list[str]:
    """Tests that ran before and are ignored now, and more ignored tests than before."""
    old, new = rust_tests(before), rust_tests(after)
    ran = {test.name for test in old if test.ignored_at is None}
    was = Counter(test.name for test in old if test.ignored_at is not None)
    now = [test for test in new if test.ignored_at is not None]
    more = len(now) > was.total()
    return [
        _marker("#[ignore]", path, test.ignored_at or test.line, test.name, files, done_when)
        for test in now
        if not was[test.name] and (more or test.name in ran)
    ]


@dataclass(frozen=True)
class _File:
    """A changed file with tests, before and after the ticket."""

    change: FileChange
    old_path: str
    was_test: bool
    is_test: bool
    by_path: bool
    """``gates.test_paths`` match its path after the ticket."""
    allowed: bool
    """An ``allow_deletions`` glob matches it."""
    before_text: str
    after_text: str
    trees: tuple[ast.Module, ast.Module] | None
    """A Python file that parses on both sides."""
    before: Counter[str]
    after: Counter[str]
    counted: bool
    """Its tests are compared by number, so a rename passes; else by name."""

    @property
    def gone(self) -> Counter[str]:
        return self.before - self.after


def _language(path: str) -> str:
    return "js" if path.endswith(JS_SUFFIXES) else Path(path).suffix


def _read(
    worktree: Path, change: FileChange, test_paths: Sequence[str], allow_deletions: Sequence[str]
) -> _File | None:
    """``change`` with its tests, or ``None`` when it isn't a test file. Rust's unit tests
    live next to the code, so every ``.rs`` file with tests is one."""
    old_path = change.old_path or change.path
    before_text, after_text = _text(change.before), ""
    target = worktree / change.path
    if not change.deleted and target.is_file() and not target.is_symlink():
        after_text = _text(target.read_bytes())
    before = Counter(name for _, name in _tests(old_path, before_text))
    after = Counter(name for _, name in _tests(change.path, after_text))
    rust = change.path.endswith(".rs")
    was_test = is_exempt(old_path, test_paths) or (old_path.endswith(".rs") and bool(before))
    is_test = is_exempt(change.path, test_paths) or (rust and bool(after))
    if not (was_test or is_test):
        return None
    trees = None
    if is_test and change.path.endswith(".py") and not change.deleted and change.before is not None:
        old_tree, new_tree = _parse(before_text), _parse(after_text)
        if old_tree is not None and new_tree is not None:
            trees = (old_tree, new_tree)
            before, after = (Counter(_py_tests(tree.body)) for tree in trees)
    return _File(
        change=change,
        old_path=old_path,
        was_test=was_test,
        is_test=is_test,
        by_path=is_exempt(change.path, test_paths),
        allowed=any(
            glob_matches(glob, path) for glob in allow_deletions for path in {old_path, change.path}
        ),
        before_text=before_text,
        after_text=after_text,
        trees=trees,
        before=before,
        after=after,
        counted=trees is not None or rust or change.path.endswith(JS_SUFFIXES),
    )


def _losses(files: Sequence[_File]) -> dict[int, list[str]]:
    """The files (by index) that lost tests, with the names that are gone. A test whose
    name is new in another changed test file has moved there and isn't lost, as long as
    all changed files together have no fewer tests than before."""
    arrived: Counter[tuple[str, str]] = Counter()
    for file in files:
        if file.is_test:
            for name, count in (file.after - file.before).items():
                arrived[_language(file.change.path), name] += count
    lost: dict[int, list[str]] = {}
    by_moves: list[int] = []
    unfound: list[str] = []
    for index, file in enumerate(files):
        if file.allowed or not file.gone:
            continue
        left: list[str] = []
        moved = 0
        for name in file.gone.elements():
            key = _language(file.old_path), name
            if arrived[key] > 0:
                arrived[key] -= 1
                moved += 1
            else:
                left.append(name)
        unfound += left
        by_number = file.counted and not file.change.deleted
        short = file.after.total() + moved < file.before.total() if by_number else bool(left)
        if short:
            lost[index] = left
        elif moved and (file.change.deleted or file.after.total() < file.before.total()):
            by_moves.append(index)
    # A file that may lose its tests takes nothing from the total.
    change = sum(
        max(file.after.total() - file.before.total(), 0 if file.allowed else -file.before.total())
        for file in files
    )
    if change < 0 and not lost:
        lost = {index: unfound for index in by_moves}
    return lost


def _removed(file: _File, gone: list[str], done_when: Sequence[str]) -> list[str]:
    """The message for tests that ``file`` lost."""
    path, old_path, names = file.change.path, file.old_path, sorted(gone)
    if file.change.deleted:
        if _named(old_path, done_when) or any(_named(name, done_when) for name in file.before):
            return [f"Deleted test file {path}{INTENDED}"]
        return [
            f"Deleted test file {path}; add it to the ticket's allow_deletions"
            " if this removal is intended"
        ]
    if file.trees is None and not path.endswith(".rs"):
        return [
            f"Removed test {name} in {old_path}{_hint((old_path, path, name), done_when)}"
            for name in names
        ]
    return [
        f"Removed tests in {old_path}: {file.before.total()} test functions before,"
        f" {file.after.total()} after (no longer found: {', '.join(names)})"
        f"{_hint((old_path, path, *names), done_when)}"
    ]


def _markers(file: _File, done_when: Sequence[str]) -> list[str]:
    """The skip and focus markers that the ticket added to ``file``."""
    change, files = file.change, (file.old_path, file.change.path)
    if change.deleted or not file.is_test:
        return []
    if file.trees is not None:
        added = {line for line, _ in change.added}
        return _python_markers(change.path, files, *file.trees, file.after_text, added, done_when)
    problems = []
    if change.path.endswith(".rs"):
        problems = _rust_markers(change.path, files, file.before_text, file.after_text, done_when)
        if not file.by_path:
            return problems
    # The textual heuristic: JS/TS, a new file, or Python that doesn't parse on either side.
    tests = _tests(change.path, file.after_text)
    for line, text in change.added:
        marker = next((m for m in MARKERS if m in text), None)
        if marker is not None:
            test = _test_at(tests, line)
            problems.append(_marker(marker, change.path, line, test, files, done_when))
    return problems


def _problems(files: Sequence[_File], done_when: Sequence[str]) -> list[str]:
    lost = _losses(files)
    problems: list[str] = []
    for index, file in enumerate(files):
        if file.allowed:
            continue
        # A deleted test file without tests, such as a helper, fails too.
        empty = file.change.deleted and file.was_test and not file.before
        if index in lost or empty:
            problems += _removed(file, lost.get(index, []), done_when)
        problems += _markers(file, done_when)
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
    of them in a file an ``allow_deletions`` glob matches), or a coverage total that
    fails its rule (``Coverage``)."""
    start = time.monotonic()
    read = (_read(worktree, change, test_paths, allow_deletions) for change in changes)
    problems = _problems([file for file in read if file is not None], done_when)
    failed = bool(problems) or coverage.state == "failed"
    lines = [*problems, coverage.text] if coverage.text else problems
    return GateResult(
        name=TEST_GUARD,
        command="test guard",
        status=GateStatus.FAILED if failed else GateStatus.PASSED,
        exit_code=None,
        duration_s=time.monotonic() - start,
        excerpt="\n".join(lines),
        failing_tests=(),
        output_lines=len(lines),
        output_truncated=False,
        log_path=None,
    )

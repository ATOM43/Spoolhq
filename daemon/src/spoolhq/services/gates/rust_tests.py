"""Rust test output: the failing tests of ``cargo test`` and ``cargo nextest``, and the lines
that belong to one failed test (pure). Every pattern runs in linear time."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

# cargo right-aligns its verbs, which tells its lines from what a test printed.
_RUNNING = "     Running "
_DOC_TESTS = "   Doc-tests "
_HASH_RE = re.compile(r"-[0-9a-f]{16}(?:\.exe)?$")
_PANIC_RE = re.compile(r"\s*thread '[^']*' (?:\(\d+\) )?panicked at ")
_PANIC_END = "note: run with `RUST_BACKTRACE"
_NEXTEST_RE = re.compile(r"\s*FAIL \[\s*[\d.]+s\] (?:\(\s*\d+/\d+\) )?(\S+ \S.*)")
_EXPECTATION_RE = re.compile(r" - (?:should panic|compile fail|compile)$")
"""What libtest adds to a test's name in its result line, but not in its ``failures:`` list."""
FAILURES = "failures:"
SUCCESSES = "successes:"
RESULT = "test result: "


@dataclass
class _Binary:
    source: str = ""
    name: str = ""
    """The binary's name without its hash; empty for doc-tests."""
    tests: list[str] = field(default_factory=list)
    marked: list[str] = field(default_factory=list)
    """From the ``test <name> ... FAILED`` lines since the last result line."""
    listed: list[str] = field(default_factory=list)
    """From the last ``failures:`` list since then."""

    def close(self, *, complete: bool) -> None:
        """The list wins over the lines once the run ended: a test can print such lines."""
        first, second = (self.listed, self.marked) if complete else (self.marked, self.listed)
        self.tests += first or second
        self.marked, self.listed = [], []


def _started(line: str) -> _Binary | None:
    if line.startswith(_DOC_TESTS):
        return _Binary(f"doc-tests {line.removeprefix(_DOC_TESTS).strip()}")
    source, found, path = line.removeprefix(_RUNNING).rpartition(" (")
    if not line.startswith(_RUNNING) or not found or not path.endswith(")"):
        return None
    name = path[:-1].replace("\\", "/").rpartition("/")[2]
    return _Binary(source.removeprefix("unittests ").strip(), _HASH_RE.sub("", name))


def rust_failing_tests(lines: Iterable[str]) -> list[str]:
    """``<source>: <test>`` for ``cargo test``, ``<crate> <test>`` for nextest, in output order.
    A source that several binaries share (``src/lib.rs`` in a workspace) gets the binary's name."""
    binaries = [_Binary()]
    nextest: list[str] = []
    listing = False
    for line in lines:
        current = binaries[-1]
        if listing and line.startswith("    ") and line.strip():
            current.listed.append(line.strip())
            continue
        listing = line == FAILURES
        if listing:
            current.listed = []  # only the last list counts
        elif line.startswith("test ") and line.endswith(" ... FAILED"):
            name = line.removeprefix("test ").removesuffix(" ... FAILED").strip()
            current.marked.append(_EXPECTATION_RE.sub("", name))
        elif line.startswith(RESULT):
            current.close(complete=True)
        elif started := _started(line):
            current.close(complete=False)
            binaries.append(started)
        elif match := _NEXTEST_RE.fullmatch(line):
            nextest.append(match[1].strip())
    binaries[-1].close(complete=False)

    sharing: dict[str, set[str]] = {}
    for binary in binaries:
        sharing.setdefault(binary.source, set()).add(binary.name)
    names = list(nextest)
    for binary in binaries:
        label = binary.source
        if len(sharing[label]) > 1:
            label = f"{label} ({binary.name})"
        if label:
            names += [f"{label}: {test}" for test in binary.tests]
        elif not nextest:  # nextest repeats what each test's own process printed
            names += binary.tests
    return names


def is_header(line: str) -> bool:
    """The line that starts what a test printed."""
    return line.startswith("---- ") and line.endswith(" stdout ----")


def starts_failure(line: str) -> bool:
    return is_header(line) or _PANIC_RE.match(line) is not None


def failure_block(lines: list[str], index: int, limit: int) -> list[int]:
    """The lines of the failure that starts at ``index``: what the failed test printed, up to
    the next test or ``failures:``; for a panic outside such a part, up to a blank line or
    its backtrace note."""
    header = is_header(lines[index])
    end = index + 1
    while end < min(index + limit, len(lines)):
        line = lines[end]
        if line == FAILURES or is_header(line) or line.startswith("[… "):  # an excerpt's own line
            break
        if not header and not line.strip():
            break
        end += 1
        if not header and line.startswith(_PANIC_END):
            break
    while not lines[end - 1].strip():
        end -= 1
    return list(range(index, end))

"""What exactly a gate failed on, as a hash: two attempts with the same one failed the same way
(T127). Only what changes by itself between two runs is replaced first; expected and actual
values stay, because they show progress. See ``docs/run-loop.md#failure-classes``.

Gate output is untrusted: every pattern runs in linear time.
"""

import hashlib
import json
import re
from collections.abc import Iterable

from spoolhq.services.gates.model import GateResult
from spoolhq.services.gates.output import (
    BLOCK_LINES,
    WEAK_PRIORITY,
    _priority,
    build_excerpt,
    diagnostic_blocks,
    excerpt_body,
    split_lines,
)

OWN_MESSAGES = ("test_guard", "file_size", "secret_scan", "acceptance", "ui_shell")
"""The built-in gates: SpoolHQ wrote every line of their output, so all of it counts."""

_ALWAYS = (
    # The first folder in the system's temp folder, and pytest's numbered one below it.
    (
        re.compile(
            r"(?<![\w.-])(?:/private)?(?:/var/folders/[^/\s]+/[^/\s]+/T|/var/tmp|/tmp)"  # noqa: S108
            r"/(?:pytest-of-[^/\s]+/pytest-\d+|[^/\s'\"`:;,()<>]+)"
        ),
        "<tmp>",
    ),
    (re.compile(r"(?i)\\temp\\(?:pytest-of-[^\\\s]+\\pytest-\d+|[^\\\s'\"`:;,()<>]+)"), "<tmp>"),
    (re.compile(r"(\blocalhost|\b127\.0\.0\.1|\b0\.0\.0\.0|\[::1\]):\d{1,5}\b"), r"\1:<port>"),
    (re.compile(r"\bat 0x[0-9a-fA-F]+|\b0x[0-9a-fA-F]{9,16}\b"), "<address>"),
    # cli-7d825f5d60473bc5, index-3f2a9c1b.js
    (
        re.compile(
            r"(?<=[-_.])(?:[0-9a-f]{16,64}(?![0-9A-Za-z])"
            r"|(?=[0-9]{0,15}[a-f])[0-9a-f]{8,15}(?=\.[A-Za-z]))"
        ),
        "<hash>",
    ),
    (re.compile(r"(\bthread '[^']*' )\(\d+\)"), r"\1(<id>)"),
    (re.compile(r"(?i)\b(pid|tid|process id|thread id|threadid)[\s=:#(]{1,3}\d+"), r"\1 <id>"),
    (re.compile(r"\(node:\d+\)"), "(node:<id>)"),
)
_OUTSIDE_VALUES = (
    # src/lib.rs:4:30, src/App.tsx(9,3), Makefile:3: at the start, eslint's "14:7  error"
    (re.compile(r"(\.[A-Za-z][A-Za-z0-9]{0,9})(?::\d+(?::\d+)?|\(\d+,\d+\))"), r"\1:<line>"),
    (re.compile(r"^([^\s:]+):\d+(?::\d+)?(?=: )"), r"\1:<line>"),
    (re.compile(r"^\d+:\d+(?=\s+error\s)"), "<line>"),
    (re.compile(r"(\", line |\(line )\d+"), r"\1<line>"),
    (
        re.compile(
            r"(?<!\d)\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?(?:Z|[+-]\d\d:?\d\d)?"
            r"|(?<![\d:])\d{1,2}:\d\d:\d\d(?:[.,]\d+)?(?![\d:])"
        ),
        "<time>",
    ),
    (
        re.compile(
            r"(?:\[\s*)?(?<![\w.])\d+(?:\.\d+)?\s?"
            r"(?:ns|µs|μs|us|ms|s|secs?|seconds?|mins?|minutes?)\b"
        ),
        "<duration>",
    ),
    # nextest's counter depends on which test ends first.
    (re.compile(r"(FAIL <duration>\]) \(\s*\d+/\d+\)"), r"\1"),
)
_VALUE_RE = re.compile(
    r"(?:E\s+)?(?:[-+] |(?:\w{1,40}: )?(?:left|right|expected|actual|received|assert)\b)"
    r"|FAILED .* - (?:AssertionError: )?assert\b",
    re.IGNORECASE,
)
"""A line with an expected or actual value: a duration or a time in it is what the test checks."""
_GUTTER_RE = re.compile(r"^\d+ (?=[|+-])")
_MESSAGE_END_RE = re.compile(r"\s*(?:❯|⎯|FAIL |>?\s*\d+ ?\|)")
"""Where a Vitest or Jest message ends: its location, a separator, the next test or the code."""


def normalise(line: str, *, source: bool = False) -> str:
    """``line`` without what changes by itself. ``source``: it is part of a diagnostic that
    shows source code, whose lines start with their number."""
    line = line.strip()
    for pattern, new in _ALWAYS:
        line = pattern.sub(new, line)
    if _VALUE_RE.match(line):
        return line
    if source:
        line = _GUTTER_RE.sub("", line)
    for pattern, new in _OUTSIDE_VALUES:
        line = pattern.sub(new, line)
    return line


def same_test(name: str) -> str:
    """A test's name for comparing: a doc-test's holds the line it is on."""
    return re.sub(r"\(line \d+\)", "(line)", name)


def _hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()


def _message(lines: list[str], block: list[int]) -> list[int]:
    """The lines under a Vitest or Jest ``FAIL`` line, which hold what was expected."""
    start = block[-1]
    if not lines[start].lstrip().startswith("FAIL ") or "FAIL [" in lines[start]:
        return []
    end = start + 1
    while end < min(start + BLOCK_LINES, len(lines)) and not _MESSAGE_END_RE.match(lines[end]):
        end += 1
    return list(range(start + 1, end))


def output_detail(tests: Iterable[str], text: str) -> str:
    """The detail of a command's output: its failing tests and its diagnostics, in any order,
    since tests that run in parallel end in any order. With neither, its excerpt. A bare
    ``error:`` line alone says too little: ``just`` and cargo end every failure with one."""
    names = sorted(same_test(name) for name in tests)
    lines = split_lines(text)
    found: list[str] = []
    strong = False
    for block in diagnostic_blocks(lines):
        strong |= any((_priority(lines[i]) or WEAK_PRIORITY) < WEAK_PRIORITY for i in block)
        texts = [lines[i] for i in [*block, *_message(lines, block)]]
        source = any(line.lstrip().startswith("--> ") for line in texts)
        found.append("\n".join(normalise(line, source=source) for line in texts))
    if names or strong:
        return _hash([names, sorted(found)])
    return _hash([normalise(line) for line in split_lines(build_excerpt(text))])


def lines_detail(lines: Iterable[str]) -> str:
    """The detail of lines SpoolHQ wrote itself: all of them count."""
    return _hash([normalise(line) for line in lines])


def gate_detail(result: GateResult) -> str:
    """The detail of a gate that didn't pass: from its full output when a command ran."""
    if result.detail:
        return result.detail
    if result.name in OWN_MESSAGES:
        return lines_detail(split_lines(result.excerpt))
    return output_detail(result.failing_tests, excerpt_body(result.excerpt))


def failure_detail(results: Iterable[GateResult]) -> str:
    """One hash of the details of every gate in ``results``."""
    return _hash([[result.name, gate_detail(result)] for result in results])

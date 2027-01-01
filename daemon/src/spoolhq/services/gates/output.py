"""Gate output: cleaning, diagnostics, the first failure, the excerpt and failing test
names (pure). Rust's are in ``rust_tests.py``."""

import re

from spoolhq.services.gates import rust_tests

EXCERPT_CHARS = 8_000
SLACK = 1.25
"""Output up to ``EXCERPT_CHARS * SLACK`` is kept whole: cutting 23 characters once hid
the errors that blocked a ticket."""
HEAD_LINES = 20
TAIL_LINES = 40
BEFORE_FAILURE_LINES = 30
# Character budgets per part, so a few huge lines can't crowd out the rest.
HEAD_CHARS = 1_200
TAIL_CHARS = 3_000
BEFORE_FAILURE_CHARS = 1_500
BLOCK_LINES = 40
"""The most lines one diagnostic keeps (its location, source context and help)."""
MARKER_CHARS = 30  # one "[… N lines cut …]" line
LAST_LINE_CHARS = 60  # "[… N more errors not shown; full log: …]" without the path
EXCERPTS_TOTAL = 21_000
"""All of an attempt's gate excerpts together: two gates at their full size."""
MIN_EXCERPT = 1_000
"""A gate whose share would be under this gets only its one-line summary."""
WEAK_PRIORITY = 4
"""``error:`` anywhere in a line, which says little about what failed."""
CUT = "[… {} lines cut …]"
"""Marks lines of the log left out."""
SHRUNK_CUT = "[… {} excerpt lines cut to fit, not log lines …]"
"""Marks lines of a stored excerpt left out when it was shrunk for the total."""

# CSI (colours, cursor moves), OSC (titles, links), charset selection and the
# two-character escapes.
_ANSI_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[@-Z\\-_]"
)
_PYTEST_RE = re.compile(r"(?:FAILED|ERROR) (.+)")
_VITEST_RE = re.compile(r"FAIL +(\S.* > .*\S)")
_JEST_FILE_RE = re.compile(r"(?:FAIL|PASS) +(\S.*?)(?: \([\d.]+ m?s\))?")
_JEST_TEST_RE = re.compile(r"  ● (\S.*)")
_JEST_NO_TEST = ("Test suite failed to run", "Console", "Cannot log after tests are done")
# Diagnostic shapes, matched at the line start by structure rather than tool name.
_LOCATION_RE = re.compile(r"\s+--> \S+:\d+:\d+")  # ruff, rustc: "  --> app/x.py:44:101"
_DIAGNOSTIC_RES = (
    re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)+: \S"),  # ruff: "line-too-long: Line too long"
    _LOCATION_RE,
    re.compile(r"\S+:\d+(?::\d+)?: (?:error:|[A-Z]+\d+ )"),  # mypy, gcc, ruff concise
    re.compile(r"\s+\d+:\d+\s+error\s+\S"),  # eslint, under a bare path line
    re.compile(r"E {2,}\S"),  # pytest's assertion lines
)
_ESLINT_RE = _DIAGNOSTIC_RES[3]
_SOURCE_RE = re.compile(r"\d+ [|+-]")  # ruff's source context: "44 |     code"
_LOG_RE = re.compile(r"\[full log: (.+)\]")
_DROPPED_RE = re.compile(r"\[… (\d+) more errors not shown(?:; full log: (.+))? …\]")


def clean(text: str) -> str:
    """``text`` without ANSI escape codes and with ``\\n`` line endings."""
    return _ANSI_RE.sub("", text).replace("\r\n", "\n")


def split_lines(text: str) -> list[str]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _priority(line: str) -> int | None:
    """Lower is stronger; ``None`` when the line isn't a failure line."""
    if line.startswith(("FAILED ", "ERROR ")):
        return 0
    if "Traceback (most recent call last)" in line:
        return 1
    # Vitest and Jest indent their FAIL and × lines.
    if line.lstrip().startswith(("FAIL ", "×", "✗")) or rust_tests.starts_failure(line):
        return 2
    if "error[" in line or " error TS" in line or ": error:" in line:
        return 3
    if any(pattern.match(line) for pattern in _DIAGNOSTIC_RES):
        return 3
    if "error:" in line:
        return WEAK_PRIORITY
    return None


def first_failure(lines: list[str]) -> int | None:
    """The index of the first line of the strongest failure kind present."""
    best: tuple[int, int] | None = None
    for index, line in enumerate(lines):
        priority = _priority(line)
        if priority is not None and (best is None or priority < best[0]):
            best = (priority, index)
            if priority == 0:
                break
    return None if best is None else best[1]


def _clip(line: str, size: int) -> str:
    return line if len(line) <= size else line[: max(size - 1, 0)] + "…"


def _continues(line: str) -> bool:
    """``line`` belongs to the diagnostic above it (indented, source context, a note)."""
    return bool(line.strip()) and (
        line[0].isspace()
        or line.startswith(("help:", "note:", "|"))
        or ": note:" in line
        or _SOURCE_RE.match(line) is not None
    )


def _eslint_file(lines: list[str], index: int) -> list[int]:
    """The bare path line an eslint error at ``index`` sits under, if any."""
    if not _ESLINT_RE.match(lines[index]):
        return []
    start = index - 1
    while start >= 0 and lines[start][:1].isspace():
        start -= 1
    return [start] if start >= 0 and lines[start].strip() else []


def diagnostic_blocks(lines: list[str]) -> list[list[int]]:
    """Each diagnostic's line indices, in output order: the line ``_priority`` matches,
    then the lines that belong to it up to a blank line or the next diagnostic. All a failed
    Rust test printed is one diagnostic; what a passing one printed is none."""
    blocks: list[list[int]] = []
    end = 0  # of the last Rust test's block
    passing = False
    for index, line in enumerate(lines):
        if index < end:
            continue
        if line == rust_tests.SUCCESSES:
            passing = True
        elif line == rust_tests.FAILURES or line.startswith(rust_tests.RESULT):
            passing = False
        if rust_tests.starts_failure(line):
            if not (passing and rust_tests.is_header(line)):
                blocks.append(rust_tests.failure_block(lines, index, BLOCK_LINES))
                end = blocks[-1][-1] + 1
            continue
        diagnostic = _priority(line) is not None
        last = blocks[-1] if blocks else None
        if (
            last is not None
            and last[-1] == index - 1
            and len(last) < BLOCK_LINES
            and _continues(line)
            and (not diagnostic or _LOCATION_RE.match(line))
        ):
            last.append(index)
        elif diagnostic:
            blocks.append([*_eslint_file(lines, index), index])
    return blocks


def _with_footer(text: str, footer: str) -> str:
    if not footer:
        return text
    return text + ("" if not text or text.endswith("\n") else "\n") + footer


def _last_line(left_out: int, log: str) -> str:
    if left_out:
        where = f"; full log: {log}" if log else ""
        return f"[… {left_out} more errors not shown{where} …]"
    return f"[full log: {log}]" if log else ""


def build_excerpt(
    text: str,
    limit: int = EXCERPT_CHARS,
    log: str = "",
    *,
    left_out_before: int = 0,
    slack: float = SLACK,
    cut: str = CUT,
) -> str:
    """One gate's output for the next prompt; at most ``limit`` chars once it is cut.

    Output up to ``limit * SLACK`` is returned whole. Otherwise the budget goes, in this
    order, to every diagnostic with its lines (``diagnostic_blocks``, each whole or not
    at all), the head, the tail and the lines before the first failure; only other lines
    are cut, marked with ``cut`` (``[… N lines cut …]``). The last line names ``log`` (the full log)
    when it is set, and how many diagnostics didn't fit (plus ``left_out_before``, those an
    earlier cut already left out).
    """
    if len(text) <= limit * slack:
        return _with_footer(text, _last_line(left_out_before, log))
    lines = split_lines(text)
    count = len(lines)
    chosen: dict[int, str] = {}
    dropped: set[int] = set()  # lines of diagnostics that didn't fit: never filler
    room = limit - LAST_LINE_CHARS - len(log)
    marker_chars = max(MARKER_CHARS, len(cut.format(99_999)) + 1)

    def take(indices: range | list[int], budget: int) -> int:
        """Add lines in ``indices`` order until one doesn't fit; returns the chars used."""
        used = 0
        budget -= marker_chars
        for index in indices:
            if index in chosen or index in dropped:
                continue
            cost = len(lines[index]) + 1
            if used + cost > budget:
                if used == 0 and budget > 1:  # one huge line: keep its start
                    chosen[index] = _clip(lines[index], budget - 1)
                    used = budget
                break
            chosen[index] = lines[index]
            used += cost
        return used + marker_chars if used else 0

    used, left_out = 0, left_out_before
    for block in diagnostic_blocks(lines):
        cost = sum(len(lines[i]) + 1 for i in block if i not in chosen) + marker_chars
        if used + cost > room:
            left_out += 1
            dropped.update(i for i in block if i not in chosen)  # a shared eslint path stays
            continue
        chosen.update((i, lines[i]) for i in block)
        used += cost
    used += take(range(min(HEAD_LINES, count)), min(HEAD_CHARS, room - used))
    failure = first_failure(lines)
    tail_room = room - used if failure is None else min(TAIL_CHARS, room - used)
    used += take(list(reversed(range(max(count - TAIL_LINES, 0), count))), tail_room)
    if failure is not None:
        window = reversed(range(max(failure - BEFORE_FAILURE_LINES, 0), failure))
        take(list(window), min(BEFORE_FAILURE_CHARS, room - used))

    parts: list[str] = []
    previous = -1
    for index in sorted(chosen):
        if index == previous + 2 and not lines[index - 1].strip():
            parts.append(lines[index - 1])  # the blank line between two diagnostics
        elif index > previous + 1:
            parts.append(cut.format(index - previous - 1))
        parts.append(chosen[index])
        previous = index
    if previous < count - 1:
        parts.append(cut.format(count - 1 - previous))
    if footer := _last_line(left_out, log):
        parts.append(footer)
    return "\n".join(parts)


def _split_footer(excerpt: str) -> tuple[str, int, str]:
    """An excerpt's body, the diagnostics its last line says were left out, and its log."""
    body, _, last = excerpt.rpartition("\n")
    if match := _LOG_RE.fullmatch(last):
        return body, 0, match[1]
    if match := _DROPPED_RE.fullmatch(last):
        return body, int(match[1]), match[2] or ""
    return excerpt, 0, ""


def excerpt_body(excerpt: str) -> str:
    """An excerpt without SpoolHQ's last line, which names the attempt's own log."""
    return _split_footer(excerpt)[0]


def excerpt_summary(excerpt: str) -> str:
    """The one line left of an excerpt when there is no room for it: its diagnostic count
    and log."""
    body, dropped, log = _split_footer(excerpt)
    count = len(diagnostic_blocks(split_lines(body))) + dropped
    where = f"; full log: {log}" if log else ""
    return f"[output left out for room: {count} diagnostics{where}]"


def _share(sizes: list[int], room: int) -> int | None:
    """The most each excerpt may keep so ``sizes`` fit ``room``, the short ones whole;
    ``None`` when all fit already."""
    left = len(sizes)
    for size in sorted(sizes):
        share = room // left
        if size > share:
            return share
        room, left = room - size, left - 1
    return None


def fit_excerpts(excerpts: list[str], total: int = EXCERPTS_TOTAL) -> list[str]:
    """``excerpts`` within ``total`` characters together, no gate left out.

    The longest are cut first, each to the same share, so a short one stays whole. While
    that share is under ``MIN_EXCERPT``, the longest gate still to cut becomes its summary
    and the rest share the room again; so only gates that can't keep ``MIN_EXCERPT`` lose
    their excerpt. A cut one is rebuilt by ``_recut`` from what it kept.
    """
    if sum(map(len, excerpts)) <= total:
        return excerpts
    summaries: dict[int, str] = {}
    while True:
        rest = [i for i in range(len(excerpts)) if i not in summaries]
        room = total - sum(map(len, summaries.values()))
        share = _share([len(excerpts[i]) for i in rest], room)
        if share is None or share >= MIN_EXCERPT:
            break
        longest = max(rest, key=lambda i: len(excerpts[i]))
        summaries[longest] = excerpt_summary(excerpts[longest])
    others = len(excerpts) - 1
    return [
        summaries[i]
        if i in summaries
        else excerpt
        if share is None or len(excerpt) <= share
        else _recut(excerpt, share, others)
        for i, excerpt in enumerate(excerpts)
    ]


def _recut(excerpt: str, limit: int, others: int) -> str:
    """``excerpt`` cut again to ``limit``: the log isn't read, so its new cut markers count
    excerpt lines (``SHRUNK_CUT``), and a first line says so and names the log."""
    body, dropped, log = _split_footer(excerpt)
    gates = "gate" if others == 1 else "gates"
    where = f"; full log: {log}" if log else ""
    header = f"[shrunk to fit alongside {others} other failing {gates}{where}]"
    limit -= len(header) + 1
    cut = build_excerpt(body, limit, log, left_out_before=dropped, slack=1.0, cut=SHRUNK_CUT)
    return f"{header}\n{cut}"


def failing_tests(text: str) -> tuple[str, ...]:
    """pytest node ids and Vitest ``file > test`` names, then Rust's, each in output order,
    deduplicated."""
    names: list[str] = []
    lines = split_lines(text)
    for line in lines:
        pytest_match = _PYTEST_RE.fullmatch(line)
        if pytest_match:
            names.append(pytest_match[1].partition(" - ")[0].strip())
            continue
        vitest_match = _VITEST_RE.fullmatch(line.strip())
        if vitest_match:
            names.append(vitest_match[1])
    names += rust_tests.rust_failing_tests(lines)
    return tuple(dict.fromkeys(name for name in names if name))


def _jest_tests(lines: list[str]) -> list[str]:
    """``<file> > <test>`` for each ``●`` line under Jest's ``FAIL <file>``."""
    names: list[str] = []
    file = None
    for line in lines:
        if match := _JEST_FILE_RE.fullmatch(line.strip()):
            file = match[1] if line.strip().startswith("FAIL") else None
        elif file and (test := _JEST_TEST_RE.fullmatch(line)):
            if not test[1].startswith(_JEST_NO_TEST):
                names.append(f"{file} > {test[1].strip()}")
    return names


def named_tests(text: str) -> tuple[str, ...]:
    """The failing tests that are more than a whole file, which pytest names when it can't
    load one; Jest's too, which ``failing_tests`` leaves out."""
    lines = split_lines(text)
    found = [name for name in failing_tests(text) if "::" in name or " > " in name]
    found += [*rust_tests.rust_failing_tests(lines), *_jest_tests(lines)]
    return tuple(dict.fromkeys(found))

"""Cleaning output, the first failure, the excerpt and failing test names."""

import re
from pathlib import Path

import pytest

from spoolhq.services.gates.output import (
    EXCERPT_CHARS,
    EXCERPTS_TOTAL,
    SLACK,
    _priority,
    build_excerpt,
    clean,
    diagnostic_blocks,
    excerpt_summary,
    failing_tests,
    first_failure,
    fit_excerpts,
)


def test_clean_strips_ansi_and_crlf() -> None:
    text = "\x1b[1;31mred\x1b[0m\r\n\x1b]0;title\x07plain\r\n\x1b(Bdone"
    assert clean(text) == "red\nplain\ndone"


def test_failed_line_wins_over_an_earlier_error() -> None:
    lines = ["warning", "error: something", "Traceback (most recent call last)", "FAILED t::x"]
    assert first_failure(lines) == 3


def test_priorities_in_order() -> None:
    assert first_failure(["x: error: a", "Traceback (most recent call last):"]) == 1
    assert first_failure(["error: a", " FAIL  src/a.test.ts > adds"]) == 1
    assert first_failure(["error: a", "src/a.ts(1,2): error TS2304: no"]) == 1
    assert first_failure(["error: a", "error[E0425]: cannot find"]) == 1
    assert first_failure(["ok", "boom error: a"]) == 1
    assert first_failure(["Error: case matters", "fine"]) is None


def test_output_that_fits_is_unchanged() -> None:
    text = "a\r\nb\n\n  c  \n"
    assert build_excerpt(text) == text


def test_excerpt_keeps_head_failure_window_and_tail() -> None:
    lines = [f"line {n}" for n in range(3_000)]
    lines[1_500] = "FAILED tests/t.py::test_x - assert False"
    excerpt = build_excerpt("\n".join(lines) + "\n")

    assert len(excerpt) <= EXCERPT_CHARS
    parts = excerpt.split("\n")
    assert parts[:20] == lines[:20]
    assert parts[20].startswith("[… ") and parts[20].endswith(" lines cut …]")
    assert parts[21:52] == lines[1_470:1_501]  # 30 lines before the failure, then it
    assert parts[-40:] == lines[-40:]
    assert sum(1 for part in parts if "lines cut" in part) == 2


def test_excerpt_without_failure_is_head_and_tail() -> None:
    lines = [f"line {n}" for n in range(3_000)]
    parts = build_excerpt("\n".join(lines)).split("\n")
    assert parts == [*lines[:20], "[… 2940 lines cut …]", *lines[-40:]]


def test_excerpt_with_huge_lines_stays_under_the_limit() -> None:
    lines = ["x" * 5_000] * 200
    lines[100] = "FAILED t::big " + "y" * 5_000
    excerpt = build_excerpt("\n".join(lines))
    assert len(excerpt) <= EXCERPT_CHARS
    assert "FAILED t::big" in excerpt


def test_failure_in_the_head_needs_no_window() -> None:
    lines = [f"line {n}" for n in range(3_000)]
    lines[5] = "error: early"
    parts = build_excerpt("\n".join(lines)).split("\n")
    assert parts[5] == "error: early"
    assert sum(1 for part in parts if "lines cut" in part) == 1


def test_failing_tests_pytest_and_vitest() -> None:
    text = "\n".join(
        [
            "FAILED tests/test_math.py::test_add - assert 2 == 3",
            "ERROR tests/test_db.py::test_conn",
            "FAILED tests/test_p.py::test_x[a - b] - boom",
            " FAIL  src/a.test.ts > adds",
            "FAIL src/b.test.ts > group > subtracts",
            " FAIL  src/c.test.ts [ src/c.test.ts ]",
            "FAILED tests/test_math.py::test_add - assert 2 == 3",
            "  FAILED indented is not a summary line",
        ]
    )
    assert failing_tests(text) == (
        "tests/test_math.py::test_add",
        "tests/test_db.py::test_conn",
        "tests/test_p.py::test_x[a",
        "src/a.test.ts > adds",
        "src/b.test.ts > group > subtracts",
    )


def test_other_tools_give_no_failing_tests() -> None:
    assert failing_tests("error[E0425]: cannot find value\n✗ broken\n") == ()


# Diagnostic-aware excerpts (T54) ------------------------------------------------------

FIXTURES = Path(__file__).parent  # the two dogfood lint logs, copied as they were
RUFF_BLOCK = """line-too-long: Line too long (109 > 100)
  --> app/services/simulations/models.py:{n}:101
   |
{n} |     __table_args__ = (UniqueConstraint("component_id", "revision_code", name="uq_{n}"),)
   |                                                                                     ^^^^^^^^^
{m} |
   |

"""


def ruff_log(count: int) -> str:
    blocks = "".join(RUFF_BLOCK.format(n=n, m=n + 1) for n in range(count))
    tail = f"Found {count} errors.\nerror: recipe `lint` failed on line 21 with exit code 1\n"
    return f"uv run --directory backend ruff check\n{blocks}{tail}"


def headers(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.startswith("line-too-long: ")]


@pytest.mark.parametrize(
    ("name", "size", "count"), [("ruff_8023", 8_023, 13), ("ruff_9308", 9_308, 15)]
)
def test_the_dogfood_logs_keep_every_diagnostic(name: str, size: int, count: int) -> None:
    text = (FIXTURES / f"{name}.log").read_text(encoding="utf-8")
    assert len(text) == size

    excerpt = build_excerpt(text, log="runs/T01/002/lint.log")

    assert excerpt == text + "[full log: runs/T01/002/lint.log]"  # within the 25% slack
    assert excerpt.count("--> ") == text.count("--> ") == count


def test_slack_ends_at_a_quarter_over_the_budget() -> None:
    text = "x\n" * int(EXCERPT_CHARS * SLACK / 2)
    assert build_excerpt(text) == text
    assert build_excerpt(text + "y\n") != text + "y\n"


def test_a_huge_log_keeps_whole_diagnostics_and_names_the_rest() -> None:
    text = ruff_log(400)
    assert len(text) >= 60_000
    blocks = [RUFF_BLOCK.format(n=n, m=n + 1).rstrip("\n") for n in range(400)]

    excerpt = build_excerpt(text, log="runs/T01/004/lint.log")

    assert len(excerpt) <= EXCERPT_CHARS
    kept = headers(excerpt)
    assert 20 < len(kept) < 400
    # Every kept diagnostic is whole, and no line of a dropped one is left behind.
    assert sum(1 for block in blocks if block + "\n" in excerpt) == len(kept)
    assert excerpt.count("  --> ") == excerpt.count("__table_args__") == len(kept)
    assert excerpt.endswith(
        f"[… {400 - len(kept)} more errors not shown; full log: runs/T01/004/lint.log …]"
    )


@pytest.mark.parametrize(
    "line",
    [
        "line-too-long: Line too long (109 > 100)",
        "  --> app/services/simulations/models.py:44:101",
        "app/main.py:12: error: Incompatible return value type [return-value]",
        "  14:7  error  'foo' is assigned a value but never used  no-unused-vars",
        "src/App.tsx(9,3): error TS2322: Type 'string' is not assignable to type 'number'.",
        "FAILED tests/test_models.py::test_unique_revision",
        "E   assert 1 == 2",
    ],
)
def test_priority_knows_each_diagnostic_shape(line: str) -> None:
    assert _priority(line) is not None
    for ordinary in ("Found 2 errors.", "   |", "collected 3 items", "warning: unused"):
        assert _priority(ordinary) is None


def test_eslint_errors_keep_their_file_line() -> None:
    lines = ["/repo/src/a.ts", "  14:7  error  'foo' unused  no-unused-vars", "  15:1  error  x  y"]
    assert diagnostic_blocks(lines) == [[0, 1], [0, 2]]


def test_only_the_recipe_line_still_gives_head_and_tail() -> None:
    lines = [f"ordinary output line {n}" for n in range(2_000)]
    lines.append("error: recipe `lint` failed on line 21 with exit code 1")
    excerpt = build_excerpt("\n".join(lines), log="runs/T01/001/lint.log")

    parts = excerpt.split("\n")
    assert parts[:20] == lines[:20]
    assert parts[-41:-1] == lines[-40:]
    assert parts[-1] == "[full log: runs/T01/001/lint.log]"
    assert len(excerpt) <= EXCERPT_CHARS


def test_filler_never_splits_a_dropped_diagnostic() -> None:
    # The tail's 40 lines would cut into the last blocks, which didn't fit.
    excerpt = build_excerpt(ruff_log(400))
    after = excerpt.rsplit(" lines cut …]\n", 1)[1]
    assert after == "error: recipe `lint` failed on line 21 with exit code 1\n" + (
        f"[… {400 - len(headers(excerpt))} more errors not shown …]"
    )
    assert "\n\nline-too-long: " in excerpt  # kept blocks keep their blank line


# The total across gates (T58) --------------------------------------------------------

GUARD = (
    "test guard: tests/test_models.py lost test_unique_revision\n[full log: runs/T01/003/guard.log]"
)


def full_excerpt(gate: str) -> str:
    """A gate excerpt at its full per-gate size: just under the slack, kept whole."""
    excerpt = build_excerpt(ruff_log(33), log=f"runs/T01/003/{gate}.log")
    assert 9_800 < len(excerpt) <= EXCERPT_CHARS * SLACK + 40
    return excerpt


def test_one_gate_under_the_total_is_unchanged() -> None:
    excerpt = build_excerpt(ruff_log(400), log="runs/T01/004/lint.log")
    assert fit_excerpts([excerpt]) == [excerpt]


SMALL = "test guard: removed tests\n" + "- tests/test_models.py::test_unique_revision\n" * 8


def test_the_largest_excerpt_shrinks_and_a_small_one_stays_whole() -> None:
    lint = full_excerpt("lint")
    assert 350 < len(SMALL) < 450

    fitted = fit_excerpts([lint, SMALL], 6_000)

    assert fitted[1] == SMALL
    assert fitted[0].startswith(
        "[shrunk to fit alongside 1 other failing gate; full log: runs/T01/003/lint.log]\n"
    )
    assert len(fitted[0]) < len(lint)
    assert sum(map(len, fitted)) <= 6_000
    assert not any(text.startswith("[output left out") for text in fitted)


def test_a_shrunk_excerpt_labels_its_cuts_and_keeps_whole_diagnostics() -> None:
    lint = build_excerpt(ruff_log(400), log="runs/T01/004/lint.log")  # already cut once
    before = int(lint.rsplit("\n", 1)[1].split()[1])
    blocks = [RUFF_BLOCK.format(n=n, m=n + 1).rstrip("\n") for n in range(400)]

    shrunk = fit_excerpts([lint, GUARD], 4_000)[0]

    lines = shrunk.split("\n")
    assert lines[0] == (
        "[shrunk to fit alongside 1 other failing gate; full log: runs/T01/004/lint.log]"
    )
    assert re.search(r"^\[… \d+ excerpt lines cut to fit, not log lines …\]$", shrunk, re.M)
    # Log-line markers are only the ones the stored excerpt already had.
    log_markers = r"\[… \d+ lines cut …\]"
    assert set(re.findall(log_markers, shrunk)) <= set(re.findall(log_markers, lint))
    kept = headers(shrunk)
    assert 0 < len(kept) < len(headers(lint))
    assert lines[2] == "line-too-long: Line too long (109 > 100)"
    assert sum(1 for block in blocks if block + "\n" in shrunk) == len(kept)
    assert shrunk.endswith(
        f"[… {400 - len(kept)} more errors not shown; full log: runs/T01/004/lint.log …]"
    )
    assert 400 - len(kept) > before


def test_an_unshrunk_excerpt_keeps_the_log_line_markers() -> None:
    lint = build_excerpt(ruff_log(400), log="runs/T01/004/lint.log")
    assert re.search(r"^\[… \d+ lines cut …\]$", lint, re.M)
    assert "excerpt lines cut" not in lint and "shrunk to fit" not in lint
    assert fit_excerpts([lint, GUARD]) == [lint, GUARD]


def test_four_full_gates_fit_the_total() -> None:
    gates = ("lint", "test", "typecheck", "build")
    excerpts = [full_excerpt(gate) for gate in gates]

    fitted = fit_excerpts(excerpts)

    assert sum(map(len, fitted)) <= EXCERPTS_TOTAL
    for gate, text in zip(gates, fitted, strict=True):
        assert text.startswith(
            f"[shrunk to fit alongside 3 other failing gates; full log: runs/T01/003/{gate}.log]"
        )
        assert headers(text)
        assert text.endswith(f"full log: runs/T01/003/{gate}.log …]")


def test_only_the_gate_under_the_floor_becomes_a_summary() -> None:
    lint, typecheck = full_excerpt("lint"), full_excerpt("typecheck")
    # Shared by both, the share is under the floor; the longest gives way first.
    fitted = fit_excerpts([lint, GUARD, typecheck], 1_900)

    assert fitted[0].startswith("[shrunk to fit alongside 2 other failing gates;")
    assert headers(fitted[0])
    assert fitted[1] == GUARD
    # 33 ruff errors and the "error: recipe" line.
    assert fitted[2] == (
        "[output left out for room: 34 diagnostics; full log: runs/T01/003/typecheck.log]"
    )
    assert sum(map(len, fitted)) <= 1_900


def test_every_gate_under_the_floor_makes_all_summaries() -> None:
    excerpts = [full_excerpt(gate) for gate in ("lint", "test", "typecheck")]

    fitted = fit_excerpts(excerpts, 1_000)

    assert fitted == [excerpt_summary(excerpt) for excerpt in excerpts]
    assert fitted[0] == (
        "[output left out for room: 34 diagnostics; full log: runs/T01/003/lint.log]"
    )


def test_a_summary_counts_the_diagnostics_already_left_out() -> None:
    lint = build_excerpt(ruff_log(400), log="runs/T01/004/lint.log")
    summary = excerpt_summary(lint)
    assert summary == "[output left out for room: 401 diagnostics; full log: runs/T01/004/lint.log]"
    assert excerpt_summary("[… 3 more errors not shown …]") == (
        "[output left out for room: 3 diagnostics]"
    )

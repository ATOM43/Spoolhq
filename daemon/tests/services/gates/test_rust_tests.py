"""Failing Rust tests and what they printed, from cargo's and nextest's output (T127)."""

from pathlib import Path

import pytest

from spoolhq.services.gates.output import (
    BLOCK_LINES,
    EXCERPT_CHARS,
    build_excerpt,
    diagnostic_blocks,
    failing_tests,
    first_failure,
)

CARGO = (Path(__file__).parent / "cargo_test.log").read_text(encoding="utf-8")
NAMES = (
    "src/lib.rs: tests::bad_value",
    "src/lib.rs: tests::returns_err",
    "tests/cli.rs: cli_fails",
)


def blocks(text: str) -> list[str]:
    lines = text.split("\n")
    return ["\n".join(lines[i] for i in block) for block in diagnostic_blocks(lines)]


def test_cargo_test_names_each_failing_test_once_with_its_source() -> None:
    assert failing_tests(CARGO) == NAMES


def test_without_a_running_line_the_name_stands_alone() -> None:
    quiet = "\n".join(line for line in CARGO.split("\n") if "Running " not in line)
    assert failing_tests(quiet) == ("tests::bad_value", "tests::returns_err", "cli_fails")


def test_a_run_cut_off_before_its_list_uses_the_result_lines() -> None:
    cut = CARGO.partition("\nfailures:")[0]
    assert failing_tests(cut) == NAMES[:2]


def test_quiet_output_has_only_the_list() -> None:
    quiet = "\n".join(line for line in CARGO.split("\n") if not line.startswith("test tests::"))
    assert failing_tests(quiet) == NAMES


def test_what_a_test_printed_is_not_a_failing_test() -> None:
    printed = 'Error: "no seed"\ntest invented ... FAILED\nfailures:\n    invented too\n'
    assert failing_tests(CARGO.replace('Error: "no seed"\n', printed)) == NAMES


def test_doc_tests_and_should_panic() -> None:
    text = """   Doc-tests ct
test src/lib.rs - f (line 5) - compile fail ... FAILED
test src/lib.rs - f (line 1) ... FAILED
     Running unittests src/main.rs (target/debug/deps/ct-3ae1e03591004fc2)
test tests::panics - should panic ... FAILED"""
    assert failing_tests(text) == (
        "doc-tests ct: src/lib.rs - f (line 5)",
        "doc-tests ct: src/lib.rs - f (line 1)",
        "src/main.rs: tests::panics",
    )


def test_a_source_two_crates_share_gets_the_binarys_name() -> None:
    text = """     Running unittests src/lib.rs (target/debug/deps/core-3ae1e03591004fc2)
test tests::a ... FAILED
     Running unittests src/lib.rs (C:\\w\\target\\debug\\deps\\my-app-7d825f5d60473bc5.exe)
test tests::a ... FAILED
     Running tests/cli.rs (target/debug/deps/cli-7d825f5d60473bc5)
test b ... FAILED"""
    assert failing_tests(text) == (
        "src/lib.rs (core): tests::a",
        "src/lib.rs (my-app): tests::a",
        "tests/cli.rs: b",
    )


def test_nextest() -> None:
    text = """        PASS [   0.007s] ct tests::ok
        FAIL [   0.008s] ct tests::bad_value
running 1 test
test tests::bad_value ... FAILED
        FAIL [  10.120s] (2/3) ct::cli cli_fails
────────────
     Summary [   0.010s] 3 tests run: 1 passed, 2 failed, 0 skipped
        FAIL [   0.008s] ct tests::bad_value"""
    assert failing_tests(text) == ("ct tests::bad_value", "ct::cli cli_fails")


def test_each_failed_tests_output_is_one_diagnostic() -> None:
    found = blocks(CARGO)
    assert found[0].startswith("---- tests::bad_value stdout ----\n\nthread 'tests::bad_value'")
    assert found[0].endswith("  left: 1\n right: 2\n" + found[0].rsplit("\n", 1)[1])
    assert found[1] == '---- tests::returns_err stdout ----\nError: "no seed"'
    assert found[3].startswith("---- cli_fails stdout ----")
    lines = CARGO.split("\n")
    assert first_failure(lines) == lines.index("---- tests::bad_value stdout ----")
    assert first_failure(["error: a", "---- t stdout ----"]) == 1


def test_a_long_log_keeps_every_block() -> None:
    noise = "a line of ordinary output\n" * 4_000
    excerpt = build_excerpt(noise + CARGO + noise, log="runs/T01/001/test.log")
    assert len(noise + CARGO + noise) > 200_000 and len(excerpt) <= EXCERPT_CHARS
    for block in blocks(CARGO):
        assert block in excerpt
    assert "  left: 1\n right: 2\n" in excerpt


def test_a_panic_is_kept_outside_and_far_down_a_block() -> None:
    panic = "thread 'main' panicked at src/main.rs:2:5:\nno config\n"
    assert blocks(f"starting\n{panic}\nbye") == [panic.rstrip("\n")]
    noted = f"{panic}note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace"
    assert blocks(f"{noted}\ntest other ... ok") == [noted]
    long = "---- t stdout ----\n" + "printed\n" * (BLOCK_LINES * 2) + panic + "\nfailures:\n"
    found = blocks(long)
    assert len(found) == 2 and found[0].count("\n") == BLOCK_LINES - 1
    assert found[1] == panic.rstrip("\n")


def test_what_a_passing_test_printed_is_no_diagnostic() -> None:
    text = (
        "successes:\n\n---- tests::ok stdout ----\nfine\n\nsuccesses:\n    tests::ok\n\nfailures:\n"
    )
    assert blocks(text) == []
    assert blocks(text + "\n---- tests::bad stdout ----\nbad") == [
        "---- tests::bad stdout ----\nbad"
    ]


@pytest.mark.parametrize("name", ["", " ", "(", "a (b"])
def test_a_line_that_only_looks_like_cargos_is_ignored(name: str) -> None:
    text = f"     Running {name}\ntest a ... FAILED\nRunning x (y)\ntest b ... FAILED"
    assert failing_tests(text) == ("a", "b")

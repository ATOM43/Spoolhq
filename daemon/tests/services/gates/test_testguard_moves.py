"""The test guard (T131): renames in JS/TS, tests that move between files, and Rust."""

import time
from pathlib import Path

import pytest

from spoolhq.services.gates import (
    DEFAULT_TEST_PATHS,
    Coverage,
    FileChange,
    GateStatus,
    check_tests,
)
from spoolhq.services.gates.rust_source import rust_tests
from tests.services.gates.test_testguard import JS, changed, guard

PASSED = (GateStatus.PASSED, "")
UNIT = """pub fn add(a: i32, b: i32) -> i32 { a + b }

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adds() { assert_eq!(add(1, 2), 3); }

    #[test]
    fn adds_negatives() { assert_eq!(add(-1, 2), 1); }
}
"""


def rust(*names: str) -> str:
    return "".join(f"#[test]\nfn {name}() {{}}\n" for name in names)


# --- JavaScript and TypeScript ----------------------------------------------------------


def test_a_renamed_vitest_test_passes(tmp_path: Path) -> None:
    after = JS.replace("adds two", "adds two numbers")
    assert guard(tmp_path, [changed(tmp_path, "src/sum.test.ts", JS, after)]) == PASSED


def test_one_vitest_test_fewer_fails_with_its_name(tmp_path: Path) -> None:
    before = JS + 'it("is third", () => {});\n'
    after = 'it("adds both", () => {});\ntest("keeps one", () => {});\n'
    status, text = guard(tmp_path, [changed(tmp_path, "src/sum.test.ts", before, after)])
    assert status is GateStatus.FAILED
    assert "Removed test adds two in src/sum.test.ts" in text
    assert "Removed test is third in src/sum.test.ts" in text
    assert "keeps one" not in text


@pytest.mark.parametrize("call", ["it.each([1, 2])", "test.concurrent.each`a\n${1}`"])
def test_each_counts_once(tmp_path: Path, call: str) -> None:
    each = f'{call}("adds %s", () => {{}});\ntest("keeps one", () => {{}});\n'
    assert guard(tmp_path, [changed(tmp_path, "src/sum.test.ts", JS, each)]) == PASSED
    after = 'test("keeps one", () => {});\n'
    _, text = guard(tmp_path, [changed(tmp_path, "src/sum.test.ts", each, after)])
    assert "Removed test adds %s in src/sum.test.ts" in text


# --- Moves ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("one", "two", "a", "b", "other"),
    [
        ("tests/test_a.py", "tests/test_b.py", "def test_a(): ...\n", "def test_b(): ...\n", ""),
        ("src/a.test.ts", "src/b.test.ts", 'it("a", f);\n', 'it("b", f);\n', ""),
        ("src/a.rs", "src/b.rs", rust("a"), rust("b"), "fn main() {}\n"),
    ],
)
def test_a_moved_test_passes_in_every_language(
    tmp_path: Path, one: str, two: str, a: str, b: str, other: str
) -> None:
    moved = [changed(tmp_path, one, a + b, b), changed(tmp_path, two, other, other + a)]
    assert guard(tmp_path, moved) == PASSED
    # The same with a new file, and when the emptied file goes.
    new = changed(tmp_path, two, None, a + b)
    assert guard(tmp_path, [FileChange(one, (a + b).encode(), deleted=True), new]) == PASSED


def test_moved_and_one_dropped_fails(tmp_path: Path) -> None:
    changes = [
        changed(tmp_path, "src/a.rs", rust("moves", "drops", "stays"), rust("stays")),
        changed(tmp_path, "src/b.rs", "fn main() {}\n", rust("moves")),
    ]
    status, text = guard(tmp_path, changes)
    assert status is GateStatus.FAILED
    assert text.startswith(
        "Removed tests in src/a.rs: 3 test functions before, 1 after (no longer found: drops);"
    )


def test_a_test_dropped_where_the_moved_one_arrives_fails(tmp_path: Path) -> None:
    changes = [
        changed(tmp_path, "src/a.rs", rust("moves"), "fn a() {}\n"),
        changed(tmp_path, "src/b.rs", rust("drops"), rust("moves")),
    ]
    status, text = guard(tmp_path, changes)
    assert status is GateStatus.FAILED
    assert "no longer found: drops" in text


def test_a_name_that_was_there_already_is_no_move(tmp_path: Path) -> None:
    changes = [
        changed(tmp_path, "src/a.rs", rust("same"), "fn a() {}\n"),
        changed(tmp_path, "src/b.rs", rust("same"), rust("same", "another")),
    ]
    status, text = guard(tmp_path, changes)
    assert status is GateStatus.FAILED and "no longer found: same" in text


def test_a_move_out_of_the_test_paths_or_the_language_fails(tmp_path: Path) -> None:
    before = "def test_a(): ...\ndef test_b(): ...\n"
    source = changed(tmp_path, "tests/test_a.py", before, "def test_b(): ...\n")
    for path, text in (("src/a.py", "def test_a(): ...\n"), ("src/a.rs", rust("test_a"))):
        target = changed(tmp_path, path, None, text)
        assert guard(tmp_path, [source, target])[0] is GateStatus.FAILED


def test_a_file_that_may_lose_tests_takes_nothing_from_a_move(tmp_path: Path) -> None:
    changes = [
        changed(tmp_path, "src/a.rs", rust("moves", "stays"), rust("stays")),
        changed(tmp_path, "src/b.rs", None, rust("moves")),
        FileChange("old/c.rs", rust("x", "y").encode(), deleted=True),
    ]
    result = check_tests(tmp_path, changes, DEFAULT_TEST_PATHS, (), Coverage(), ["old/*.rs"])
    assert (result.status, result.excerpt) == PASSED


# --- Rust -------------------------------------------------------------------------------


def test_a_removed_unit_test_fails(tmp_path: Path) -> None:
    after = UNIT.replace("    #[test]\n    fn adds() { assert_eq!(add(1, 2), 3); }\n", "")
    status, text = guard(tmp_path, [changed(tmp_path, "src/lib.rs", UNIT, after)])
    assert status is GateStatus.FAILED
    assert text == (
        "Removed tests in src/lib.rs: 2 test functions before, 1 after (no longer found: adds);"
        " add the file to the ticket's allow_deletions if this is intended"
    )
    renamed = UNIT.replace("fn adds()", "fn adds_two()")
    assert guard(tmp_path, [changed(tmp_path, "src/lib.rs", UNIT, renamed)]) == PASSED


@pytest.mark.parametrize(
    "attribute", ["#[ignore]", '#[ignore = "slow"]', "#[cfg_attr(windows, ignore)]"]
)
def test_a_new_ignore_fails(tmp_path: Path, attribute: str) -> None:
    after = UNIT.replace("    fn adds()", f"    {attribute}\n    fn adds()")
    status, text = guard(tmp_path, [changed(tmp_path, "src/lib.rs", UNIT, after)])
    assert status is GateStatus.FAILED
    assert text.startswith("Added #[ignore] in src/lib.rs:8 (adds);")
    # One that was there stays allowed, also on a renamed test.
    renamed = after.replace("fn adds()", "fn adds_two()")
    assert guard(tmp_path, [changed(tmp_path, "src/lib.rs", after, renamed)]) == PASSED
    # Taking it from one test and giving it to another isn't.
    other = UNIT.replace("    fn adds_neg", f"    {attribute}\n    fn adds_neg")
    assert guard(tmp_path, [changed(tmp_path, "src/lib.rs", after, other)])[0] is GateStatus.FAILED


def test_a_deleted_rust_file_fails_only_with_tests(tmp_path: Path) -> None:
    gone = FileChange("src/a.rs", UNIT.encode(), deleted=True)
    status, text = guard(tmp_path, [gone])
    assert status is GateStatus.FAILED and text.startswith("Deleted test file src/a.rs;")
    assert guard(tmp_path, [FileChange("src/a.rs", b"fn a() {}\n", deleted=True)]) == PASSED
    allowed = check_tests(tmp_path, [gone], DEFAULT_TEST_PATHS, (), Coverage(), ["src/a.rs"])
    assert allowed.status is GateStatus.PASSED


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("#[tokio::test]\nasync fn a() {}", ["a"]),
        ('#[tokio::test(flavor = "multi_thread")]\npub(crate) async fn a() {}', ["a"]),
        ("#[test]\n#[should_panic(expected = \"]\")]\n// why\n/// doc\nfn a() {}", ["a"]),
        ("#[test] #[allow(x)] unsafe extern \"C\" fn r#a() {}", ["a"]),
        ("# [ core :: prelude :: v1 :: test ]\nfn a() {}", ["a"]),
        ("// #[test]\nfn a() {}", []),
        ("/* /* */ #[test] fn a() {} */ #[test] fn b() {}", ["b"]),
        ('const S: &str = "#[test] fn a() {}";', []),
        ('const S: &str = "\\"#[test] fn a() {}";', []),
        ('const S: &str = r##"" "# #[test] fn a() {}"##; #[test] fn b() {}', ["b"]),
        ("fn f<'a>(x: &'a str) { let q = '\"'; let r = '\\''; } #[test] fn b() {}", ["b"]),
        ("let c = b'\"'; let u = '\\u{1F600}';\n#[test]\nfn b() {}", ["b"]),
        ("#[test_case(1)]\nfn a() {}\n#[testing]\nfn b() {}\n#[cfg(test)]\nfn c() {}", []),
        ("#[test]\nstruct A; fn b() {}", []),
        ("#![cfg(test)]\n#[test]\r\nfn a() {}\r\n", ["a"]),
        ('"open #[test] fn a() {}', []),
        ("#[test", []),
    ],
)  # fmt: skip
def test_what_counts_as_a_rust_test(text: str, names: list[str]) -> None:
    assert [test.name for test in rust_tests(text)] == names


def test_the_lines_survive_comments_and_strings() -> None:
    [test] = rust_tests('/* a\nb */\nconst S: &str = "x\ny";\n#[test]\n#[ignore]\nfn a() {}\n')
    assert (test.line, test.ignored_at) == (7, 6)


@pytest.mark.parametrize(
    ("path", "piece"),
    [
        ("src/a.rs", "/*"),
        ("src/a.rs", '"'),
        ("src/a.rs", 'r#"'),
        ("src/a.rs", "'a"),
        ("src/a.rs", "#["),
        ("src/a.rs", "#[a] pub("),
        ("src/a.rs", "#[test] fn a() {} "),
        ("src/a.test.ts", "it."),
        ("src/a.test.ts", "it.each "),
        ("src/a.test.ts", 'it("'),
        ("src/a.test.ts", ")( "),
        ("tests/test_a.py", "def test"),
        ("tests/test_a.py", " "),
    ],
)
def test_a_line_of_a_megabyte_is_read_quickly(tmp_path: Path, path: str, piece: str) -> None:
    text = piece * (1_000_000 // len(piece))
    start = time.perf_counter()
    guard(tmp_path, [changed(tmp_path, path, text, text + "x")])
    assert time.perf_counter() - start < 10

"""The test guard: deleted, removed, skipped or focused tests fail unless the ticket's
allow_deletions covers the file (a "Done when" item naming them only changes the message);
coverage may fall at most half a point."""

from pathlib import Path

import pytest

from spoolhq.services.gates import (
    DEFAULT_TEST_PATHS,
    Coverage,
    FileChange,
    GateResult,
    GateStatus,
    check_tests,
)

PY = "def test_limit_at_50hz():\n    pass\n\n\ndef test_other():\n    pass\n"
JS = 'it("adds two", () => {});\ntest("keeps one", () => {});\n'


def guard(
    tmp_path: Path,
    changes: list[FileChange],
    done_when: tuple[str, ...] = (),
    coverage: Coverage | None = None,
) -> tuple[GateStatus, str]:
    result = check_tests(tmp_path, changes, DEFAULT_TEST_PATHS, done_when, coverage or Coverage())
    return result.status, result.excerpt


def changed(tmp_path: Path, path: str, before: str | None, after: str) -> FileChange:
    """``path`` now holds ``after``; its added lines are those not in ``before``."""
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_text(after, encoding="utf-8")
    old = (before or "").splitlines()
    added = tuple(
        (number, line) for number, line in enumerate(after.splitlines(), start=1) if line not in old
    )
    return FileChange(path, None if before is None else before.encode(), added=added)


def test_a_deleted_test_file_fails(tmp_path: Path) -> None:
    change = FileChange("backend/tests/test_review.py", PY.encode(), deleted=True)
    status, text = guard(tmp_path, [change])
    assert status is GateStatus.FAILED
    assert text.startswith("Deleted test file backend/tests/test_review.py")


def test_a_removed_python_test_fails_with_its_name(tmp_path: Path) -> None:
    after = "def test_other():\n    pass\n"
    status, text = guard(tmp_path, [changed(tmp_path, "backend/tests/test_review.py", PY, after)])
    assert status is GateStatus.FAILED
    assert text == (
        "Removed tests in backend/tests/test_review.py: 2 test functions before, 1 after"
        " (no longer found: test_limit_at_50hz); add the file to the ticket's"
        " allow_deletions if this is intended"
    )


def test_a_removed_js_test_fails(tmp_path: Path) -> None:
    after = 'test("keeps one", () => {});\n'
    status, text = guard(tmp_path, [changed(tmp_path, "src/sum.test.ts", JS, after)])
    assert status is GateStatus.FAILED
    assert "Removed test adds two in src/sum.test.ts" in text


@pytest.mark.parametrize(
    ("path", "before", "after", "marker"),
    [
        ("tests/test_a.py", PY, "import pytest\n@pytest.mark.skip\n" + PY, "pytest.mark.skip"),
        ("src/sum.test.ts", JS, JS.replace('it("adds', 'it.only("adds'), ".only("),
        ("src/sum.spec.js", JS, JS.replace('it("adds', 'xit("adds'), "xit("),
    ],
)
def test_an_added_skip_or_focus_marker_fails(
    tmp_path: Path, path: str, before: str, after: str, marker: str
) -> None:
    status, text = guard(tmp_path, [changed(tmp_path, path, before, after)])
    assert status is GateStatus.FAILED
    assert f"Added {marker} in {path}:" in text


def test_a_skip_marker_names_its_test(tmp_path: Path) -> None:
    after = "import pytest\n@pytest.mark.skip\n" + PY
    _, text = guard(tmp_path, [changed(tmp_path, "tests/test_a.py", PY, after)])
    assert text == (
        "Added pytest.mark.skip in tests/test_a.py:2 (test_limit_at_50hz); add the file"
        " to the ticket's allow_deletions if this is intended"
    )


INTENDED = (
    "; the ticket's Done when names it, so this looks intended, but it must be declared"
    " in the ticket's allow_deletions to be permitted"
)


@pytest.mark.parametrize(
    "item",
    ["Remove `test_limit_at_50hz`, it tests the old limit", "Delete backend/tests/test_review.py"],
)
def test_done_when_naming_a_removed_test_no_longer_exempts_it(tmp_path: Path, item: str) -> None:
    after = "def test_other():\n    pass\n"
    removed = changed(tmp_path, "backend/tests/test_review.py", PY, after)
    status, text = guard(tmp_path, [removed], (item,))
    assert status is GateStatus.FAILED
    assert text.endswith(INTENDED)


def test_done_when_naming_a_deleted_file_no_longer_exempts_it(tmp_path: Path) -> None:
    change = FileChange("backend/tests/test_review.py", PY.encode(), deleted=True)
    named = ("Remove backend/tests/test_review.py",)
    status, text = guard(tmp_path, [change], named)
    assert status is GateStatus.FAILED
    assert text == f"Deleted test file backend/tests/test_review.py{INTENDED}"
    assert "allow_deletions" in text


def test_the_named_deletion_passes_once_declared_in_allow_deletions(tmp_path: Path) -> None:
    change = FileChange("backend/tests/test_review.py", PY.encode(), deleted=True)
    named = ("Remove backend/tests/test_review.py",)
    result = check_tests(
        tmp_path, [change], DEFAULT_TEST_PATHS, named, Coverage(), ("backend/tests/test_review.py",)
    )
    assert (result.status, result.excerpt) == (GateStatus.PASSED, "")


def test_an_unrelated_done_when_keeps_the_plain_hint(tmp_path: Path) -> None:
    change = FileChange("backend/tests/test_review.py", PY.encode(), deleted=True)
    _, text = guard(tmp_path, [change], ("Remove tests/test_review.py",))
    assert INTENDED not in text and text.endswith("if this removal is intended")


def test_done_when_naming_a_skipped_test_no_longer_exempts_it(tmp_path: Path) -> None:
    after = "import pytest\n@pytest.mark.skip\n" + PY
    change = changed(tmp_path, "tests/test_a.py", PY, after)
    status, text = guard(tmp_path, [change], ("Skip test_limit_at_50hz until T12",))
    assert status is GateStatus.FAILED
    assert text.endswith(INTENDED)


def test_done_when_naming_a_js_test_no_longer_exempts_its_removal(tmp_path: Path) -> None:
    change = changed(tmp_path, "web/sum.test.ts", JS, 'test("keeps one", () => {});\n')
    status, text = guard(tmp_path, [change], ('Remove the "adds two" test',))
    assert status is GateStatus.FAILED
    assert text == f"Removed test adds two in web/sum.test.ts{INTENDED}"


def test_renaming_a_test_file_without_removing_tests_passes(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_new.py").write_text(PY, encoding="utf-8")
    rename = FileChange("tests/test_new.py", PY.encode(), old_path="tests/test_old.py")
    assert guard(tmp_path, [rename])[0] is GateStatus.PASSED


def test_non_test_files_are_ignored(tmp_path: Path) -> None:
    change = changed(tmp_path, "src/stream.py", PY, "x = it.skip(3)\n")
    assert guard(tmp_path, [change])[0] is GateStatus.PASSED


def test_coverage_more_than_half_a_point_down_fails(tmp_path: Path) -> None:
    status, text = guard(tmp_path, [], coverage=Coverage(88.4, 91.2))
    assert status is GateStatus.FAILED
    assert text == "Coverage fell from 91.2% to 88.4%"


def test_coverage_within_half_a_point_passes(tmp_path: Path) -> None:
    assert guard(tmp_path, [], coverage=Coverage(90.9, 91.2)) == (
        GateStatus.PASSED,
        "Coverage 90.9% (main 91.2%)",
    )
    assert guard(tmp_path, [], coverage=Coverage(90.7, 91.2))[0] is GateStatus.PASSED


def test_a_skipped_coverage_check_says_why(tmp_path: Path) -> None:
    note = "Coverage not compared: no gates.coverage_report in project.yaml"
    assert guard(tmp_path, [], coverage=Coverage(note=note)) == (GateStatus.PASSED, note)


def test_a_coverage_problem_fails_the_guard(tmp_path: Path) -> None:
    problem = "Coverage report coverage.xml wasn't written; the test command must write it"
    coverage = Coverage(stored=91.2, problem=problem)
    assert guard(tmp_path, [], coverage=coverage) == (GateStatus.FAILED, problem)


# allow_deletions: a ticket may declare the test files it removes ------------------------

ITEMS = ("backend/tests/test_items.py", "backend/tests/test_items_api.py")


def declared(tmp_path: Path, paths: tuple[str, ...], globs: tuple[str, ...]) -> GateResult:
    changes = [FileChange(path, PY.encode(), deleted=True) for path in paths]
    return check_tests(tmp_path, changes, DEFAULT_TEST_PATHS, (), Coverage(), globs)


def test_declared_deletions_pass(tmp_path: Path) -> None:
    result = declared(tmp_path, ITEMS, ("backend/tests/test_items*.py",))
    assert (result.status, result.excerpt) == (GateStatus.PASSED, "")


def test_an_undeclared_deletion_still_fails_and_names_the_field(tmp_path: Path) -> None:
    paths = (*ITEMS, "backend/tests/test_users.py")
    result = declared(tmp_path, paths, ("backend/tests/test_items*.py",))
    assert result.status is GateStatus.FAILED
    assert result.excerpt == (
        "Deleted test file backend/tests/test_users.py; add it to the ticket's"
        " allow_deletions if this removal is intended"
    )


def test_without_allow_deletions_every_deletion_fails_as_before(tmp_path: Path) -> None:
    result = declared(tmp_path, ITEMS, ())
    assert result.status is GateStatus.FAILED
    assert [line.split(";")[0] for line in result.excerpt.splitlines()] == [
        f"Deleted test file {path}" for path in ITEMS
    ]

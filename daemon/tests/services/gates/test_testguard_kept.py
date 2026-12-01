"""The test guard on a test file the ticket keeps (T60): Python tests are counted with
``ast``, added skip markers fail, JS/TS gets the textual check, and a file the ticket's
``allow_deletions`` covers is exempt."""

from pathlib import Path

import pytest

from spoolhq.services.gates import DEFAULT_TEST_PATHS, Coverage, GateStatus, check_tests
from tests.services.gates.test_testguard import JS, PY, changed

PATH = "backend/tests/test_review.py"


def guard(
    tmp_path: Path, path: str, before: str, after: str, globs: tuple[str, ...] = ()
) -> tuple[GateStatus, str]:
    change = changed(tmp_path, path, before, after)
    result = check_tests(tmp_path, [change], DEFAULT_TEST_PATHS, (), Coverage(), globs)
    return result.status, result.excerpt


def test_losing_one_test_function_fails_with_both_counts(tmp_path: Path) -> None:
    status, text = guard(tmp_path, PATH, PY, "def test_other():\n    pass\n")
    assert status is GateStatus.FAILED
    assert text.startswith(f"Removed tests in {PATH}: 2 test functions before, 1 after")
    assert "allow_deletions" in text


def test_a_renamed_test_passes(tmp_path: Path) -> None:
    after = PY.replace("test_limit_at_50hz", "test_limit_at_sixty_hz")
    assert guard(tmp_path, PATH, PY, after) == (GateStatus.PASSED, "")


def test_an_async_test_removal_fails(tmp_path: Path) -> None:
    before = PY + "\n\nasync def test_stream():\n    pass\n"
    status, text = guard(tmp_path, PATH, before, PY)
    assert status is GateStatus.FAILED
    assert "3 test functions before, 2 after (no longer found: test_stream)" in text


def test_a_removal_inside_a_test_class_fails(tmp_path: Path) -> None:
    after = "class TestLimits:\n    def test_low(self):\n        pass\n"
    before = after + "\n    async def test_high(self):\n        pass\n"
    status, text = guard(tmp_path, PATH, before, after)
    assert status is GateStatus.FAILED
    assert "2 test functions before, 1 after (no longer found: test_high)" in text


def test_helpers_and_nested_functions_are_not_counted(tmp_path: Path) -> None:
    before = PY + "\n\ndef helper():\n    def test_inner():\n        pass\n"
    assert guard(tmp_path, PATH, before, PY)[0] is GateStatus.PASSED


def skipped(decorator: str) -> str:
    return "import pytest\nimport unittest\n\n" + PY.replace(
        "def test_limit", f"{decorator}\ndef test_limit"
    )


def test_pytest_mark_skip_added_fails(tmp_path: Path) -> None:
    status, text = guard(tmp_path, PATH, PY, skipped("@pytest.mark.skip"))
    assert status is GateStatus.FAILED
    assert text.startswith(f"Added pytest.mark.skip in {PATH}:4 (test_limit_at_50hz)")


def test_pytest_mark_skipif_added_fails(tmp_path: Path) -> None:
    status, text = guard(tmp_path, PATH, PY, skipped('@pytest.mark.skipif(True, reason="x")'))
    assert status is GateStatus.FAILED
    assert text.startswith(f"Added pytest.mark.skipif in {PATH}:4")


def test_pytest_mark_xfail_added_fails(tmp_path: Path) -> None:
    status, text = guard(tmp_path, PATH, PY, skipped("@pytest.mark.xfail"))
    assert status is GateStatus.FAILED
    assert text.startswith(f"Added pytest.mark.xfail in {PATH}:4")


def test_module_level_pytest_skip_added_fails(tmp_path: Path) -> None:
    after = 'import pytest\n\npytest.skip("later", allow_module_level=True)\n\n' + PY
    status, text = guard(tmp_path, PATH, PY, after)
    assert status is GateStatus.FAILED
    assert text.startswith(f"Added pytest.skip( in {PATH}:3")


def test_unittest_skip_added_fails(tmp_path: Path) -> None:
    status, text = guard(tmp_path, PATH, PY, skipped('@unittest.skip("later")'))
    assert status is GateStatus.FAILED
    assert text.startswith(f"Added unittest.skip in {PATH}:4")


def test_unittest_expected_failure_added_fails(tmp_path: Path) -> None:
    status, text = guard(tmp_path, PATH, PY, skipped("@unittest.expectedFailure"))
    assert status is GateStatus.FAILED
    assert text.startswith(f"Added unittest.expectedFailure in {PATH}:4")


@pytest.mark.parametrize(
    ("header", "label"),
    [
        ("from pytest import mark\n\npytestmark = mark.skip\n", "pytest.mark.skip"),
        ("from unittest import skip\n\n\n@skip('x')\nclass TestX:\n    pass\n", "skip"),
    ],
)
def test_imported_and_module_wide_markers_fail(tmp_path: Path, header: str, label: str) -> None:
    status, text = guard(tmp_path, PATH, PY, header + "\n\n" + PY)
    assert status is GateStatus.FAILED
    assert f"Added {label} in {PATH}:" in text


def test_a_marker_already_in_the_base_passes(tmp_path: Path) -> None:
    before = skipped("@pytest.mark.skip")
    after = before + "\n\ndef test_third():\n    pass\n"
    assert guard(tmp_path, PATH, before, after) == (GateStatus.PASSED, "")


def test_a_moved_marker_passes(tmp_path: Path) -> None:
    """Counted, not diffed: a decorator that moves with its test is not new."""
    before = skipped("@pytest.mark.skip")
    after = (
        "import pytest\nimport unittest\n\n\ndef test_other():\n    pass\n\n\n"
        "@pytest.mark.skip\ndef test_limit_at_50hz():\n    pass\n"
    )
    assert guard(tmp_path, PATH, before, after) == (GateStatus.PASSED, "")


@pytest.mark.parametrize(
    ("old", "new", "marker"),
    [
        ('it("adds', 'it.skip("adds', ".skip("),
        ('test("keeps', 'test.only("keeps', ".only("),
    ],
)
def test_js_skip_and_only_added_fail(tmp_path: Path, old: str, new: str, marker: str) -> None:
    status, text = guard(tmp_path, "src/sum.test.ts", JS, JS.replace(old, new))
    assert status is GateStatus.FAILED
    assert f"Added {marker} in src/sum.test.ts:" in text


def test_js_describe_skip_added_fails(tmp_path: Path) -> None:
    after = 'describe.skip("sum", () => {\n' + JS + "});\n"
    status, text = guard(tmp_path, "src/sum.test.ts", JS, after)
    assert status is GateStatus.FAILED
    assert text.startswith("Added .skip( in src/sum.test.ts:1")


def test_allow_deletions_exempts_a_gutted_file(tmp_path: Path) -> None:
    after = "import pytest\n\npytest.skip('gone', allow_module_level=True)\n"
    globs = ("backend/tests/test_review*.py",)
    assert guard(tmp_path, PATH, PY, after, globs) == (GateStatus.PASSED, "")
    js_after = 'it.only("adds two", () => {});\n'
    assert guard(tmp_path, "src/sum.test.ts", JS, js_after, ("src/*.test.ts",))[0] is (
        GateStatus.PASSED
    )


def test_a_glob_for_another_file_does_not_exempt(tmp_path: Path) -> None:
    status, _ = guard(tmp_path, PATH, PY, "", ("backend/tests/test_items*.py",))
    assert status is GateStatus.FAILED


def test_no_test_file_changed_behaves_as_before(tmp_path: Path) -> None:
    result = check_tests(tmp_path, [], DEFAULT_TEST_PATHS, (), Coverage(), ("a/b.py",))
    assert (result.status, result.excerpt) == (GateStatus.PASSED, "")
    change = changed(tmp_path, "src/app.py", PY, "")
    assert check_tests(tmp_path, [change], DEFAULT_TEST_PATHS, (), Coverage()).status is (
        GateStatus.PASSED
    )


def test_a_file_that_no_longer_parses_falls_back_to_the_textual_check(tmp_path: Path) -> None:
    broken = "def test_other(:\n    pass\n"
    status, text = guard(tmp_path, PATH, PY, broken)
    assert status is GateStatus.FAILED
    assert text.startswith(f"Removed test test_limit_at_50hz in {PATH}")
    kept = PY + "\ndef broken(:\n"
    assert guard(tmp_path, PATH, PY, kept) == (GateStatus.PASSED, "")
    skipped_text = "import pytest\n@pytest.mark.skip\n" + PY + "\ndef broken(:\n"
    assert guard(tmp_path, PATH, PY, skipped_text)[0] is GateStatus.FAILED

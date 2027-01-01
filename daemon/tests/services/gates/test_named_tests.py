"""The failing tests that are more than a whole file, from real output: Jest 30, Vitest and
Cargo; pytest's is in ``runloop/test_bug_proof.py``, where it really runs."""

from pathlib import Path

import pytest

from spoolhq.services.gates import named_tests
from spoolhq.services.gates.output import clean, failing_tests

LOGS = Path(__file__).parent


def read(name: str) -> str:
    return clean((LOGS / name).read_text(encoding="utf-8"))


def test_jest() -> None:
    text = read("jest.log")
    names = ("src/desk.test.js > desk › has a limit", "src/desk.test.js > returns a book")
    assert named_tests(text) == names
    assert failing_tests(text) == ()  # the other gates stay as they were


def test_vitest() -> None:
    assert named_tests(read("vitest.log")) == ("desk.test.mjs > desk > has a limit",)


def test_cargo() -> None:
    text = read("cargo_test.log")
    assert named_tests(text) == failing_tests(text) != ()


@pytest.mark.parametrize(
    "text",
    [
        "ERROR tests/test_desk.py\n!!! Interrupted: 1 error during collection !!!",
        "ERROR tests/test_desk.py - ModuleNotFoundError: No module named 'shelf'",
        "FAILED (failures=1)",  # unittest's last line
        "error[E0425]: cannot find function `limit` in this scope\n --> tests/desk.rs:3:5",
        " FAIL  gone.test.ts [ gone.test.ts ]",
        "FAIL src/gone.test.js\n  ● Test suite failed to run\n\n    Cannot find module './shelf'",
        "PASS src/desk.test.js\n  ● desk › lends",
        "",
    ],
)
def test_a_whole_file_is_no_test(text: str) -> None:
    assert named_tests(text) == ()

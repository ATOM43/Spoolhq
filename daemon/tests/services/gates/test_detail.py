"""What two attempts are compared by: a hash of what failed, without what changes by itself."""

import re
import time

import pytest

from spoolhq.services.gates import GateStatus, failure_detail
from spoolhq.services.gates.detail import normalise, output_detail
from spoolhq.services.gates.model import GateName, GateResult
from spoolhq.services.gates.output import build_excerpt, clean, failing_tests
from tests.services.gates.test_rust_tests import CARGO


def detail(text: str) -> str:
    return output_detail(failing_tests(text), text)


def result(name: GateName, excerpt: str) -> GateResult:
    return GateResult(name, name, GateStatus.FAILED, 1, 0.1, excerpt, (), 1, False, None)


def test_only_what_changes_by_itself_differs() -> None:
    other = CARGO
    for old, new in [
        ("(8262)", "(99)"),
        ("3ae1e03591004fc2", "0123456789abcdef"),
        ("7d825f5d60473bc5", "fedcba9876543210"),
        ("12ms", "1.5s"),
        ("6.80s", "0.02s"),
        ("lib.rs:4:30", "lib.rs:14:3"),
    ]:
        assert old in other
        other = other.replace(old, new)
    assert detail(other) == detail(CARGO)


def test_another_value_message_or_test_differs() -> None:
    texts = [
        CARGO,
        CARGO.replace("left: 1", "left: 3"),
        CARGO.replace("no seed", "no table"),
        CARGO[CARGO.index("     Running tests/cli.rs") :],
        re.sub(r"(?s)---- tests::returns_err.*?\n\n\n", "", CARGO).replace(
            "    tests::returns_err\n", ""
        ),
    ]
    assert len({detail(text) for text in texts}) == len(texts)


def test_the_order_tests_end_in_does_not_count() -> None:
    first, second = "---- a stdout ----\nx\n", "---- b stdout ----\ny\n"
    ends = "\nfailures:\n    a\n    b\n\ntest result: FAILED.\n"
    assert detail(f"failures:\n\n{first}{second}{ends}") == detail(
        f"failures:\n\n{second}{first}{ends}"
    )


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("finished in 0.12s", "finished in 1 min"),
        ("[   0.008s]", "[  12.000s]"),
        ("at 2026-12-26T10:00:01.5Z", "at 2027-01-01 00:00:00+01:00"),
        ("10:00:01 failed", "11:59:59 failed"),
        ("thread 'a::b' (12) panicked", "thread 'a::b' (7) panicked"),
        ("pid 123 died", "pid=9 died"),
        ("<Foo object at 0x7f8a1c2b3d40>", "<Foo object at 0x55d0c0ffee10>"),
        ("run deps/cli-7d825f5d60473bc5", "run deps/cli-0000000000000001"),
        ("load index-3f2a9c1b.js", "load index-99aabbcc.js"),
        ("open /tmp/tmpab12/x.db", "open /tmp/tmpzz/x.db"),
        ("/tmp/pytest-of-me/pytest-1/t0/x", "/tmp/pytest-of-me/pytest-22/t0/x"),  # noqa: S108
        ("/var/folders/a/b/T/q/x", "/private/var/folders/c/d/T/r/x"),
        (r"C:\Users\me\AppData\Local\Temp\q1\x", r"C:\Users\me\AppData\Local\Temp\r2\x"),
        ("GET http://127.0.0.1:41233/a", "GET http://127.0.0.1:5/a"),
        ("localhost:3000 refused", "localhost:3001 refused"),
        ("src/a.py:3:1: error: x", "src/a.py:30: error: x"),
        ("src/App.tsx(9,3): error TS1", "src/App.tsx(10,31): error TS1"),
        ('File "a.py", line 3, in f', 'File "a.py", line 33, in f'),
        ("  14:7  error  no", "  2:17  error  no"),
        ("Makefile:3: *** stop", "Makefile:4: *** stop"),
    ],
)
def test_what_is_replaced(one: str, other: str) -> None:
    assert normalise(one) == normalise(other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("  left: 5ms", "  left: 7ms"),
        ("E   assert '5s' == '7s'", "E   assert '6s' == '7s'"),
        ("FAILED t.py::a - assert '5s' == '7s'", "FAILED t.py::a - assert '6s' == '7s'"),
        ("AssertionError: expected 1 to be 2", "AssertionError: expected 3 to be 2"),
        ("Coverage fell from 99.0% to 97.0%", "Coverage fell from 99.0% to 98.0%"),
        ("exit 2", "exit 3"),
        ("a.py: 512 lines, over the limit", "a.py: 501 lines, over the limit"),
        ("mask 0xff00ff00", "mask 0xff00ff01"),
        ("open src/tmp/a", "open src/tmp/b"),
        ("got v1.2.3", "got v1.2.4"),
        ("order-12345678 lost", "order-12345679 lost"),
        ("GET http://example.org/1", "GET http://example.org/2"),
    ],
)
def test_what_stays(one: str, other: str) -> None:
    assert normalise(one) != normalise(other)


RUFF = "line-too-long: Line too long\n  --> app/x.py:{n}:101\n   |\n{n} |     x = 1\n   |     ^\n"
ESLINT = "/repo/src/a.ts\n  {n}:7  error  'foo' unused  no-unused-vars\n"
MYPY = "src/app.py:{n}:1: error: Name 'x' is not defined\n"
CLIPPY = "error: unused variable: `x`\n  --> src/main.rs:{n}:9\n   |\n{n} |     let x = 1;\n"


@pytest.mark.parametrize("log", [RUFF, ESLINT, MYPY, CLIPPY])
def test_the_same_lint_error_on_another_line_is_the_same(log: str) -> None:
    # just's last line is there whatever failed.
    tail = "error: recipe `lint` failed on line 21 with exit code 1\n"
    one, other = log.replace("{n}", "9") + tail, log.replace("{n}", "120") + tail
    assert detail(one) == detail(other)
    assert detail(one) != detail(one.replace("x", "y").replace("foo", "bar"))
    assert detail(one) != detail(log.replace("{n}", "3") + one)  # one more of them


VITEST = """ FAIL  src/a.test.ts > adds
AssertionError: expected 5 to be 4 // Object.is equality

- Expected
+ Received

- 4
+ 5

 ❯ src/a.test.ts:5:13
      5|   expect(add(2, 2)).toBe(4)
"""


def test_a_vitest_message_counts_and_the_code_under_it_does_not() -> None:
    assert detail(VITEST) != detail(VITEST.replace("5 to be 4", "6 to be 4"))
    assert detail(VITEST) == detail(VITEST.replace("5:13", "9:13").replace("5|", "9|"))


def test_output_no_rule_knows_counts_as_a_whole() -> None:
    tail = "\nerror: recipe `test` failed on line 3 with exit code 1\n"
    assert detail("it broke here" + tail) == detail("it broke here" + tail)
    assert detail("it broke here" + tail) != detail("it broke there" + tail)


def test_the_attempts_own_log_path_does_not_count() -> None:
    one, other = (
        result("lint", build_excerpt("it broke\n", log=f"runs/T01/00{n}/lint.log")) for n in (1, 2)
    )
    assert failure_detail([one]) == failure_detail([other])


def test_a_doc_test_that_moved_is_the_same_test() -> None:
    names = [f"doc-tests ct: src/lib.rs - f (line {n})" for n in (5, 9)]
    assert output_detail(names[:1], "") == output_detail(names[1:], "")
    assert output_detail(["t.py::a[5ms]"], "") != output_detail(["t.py::a[7ms]"], "")


@pytest.mark.parametrize("name", ["test_guard", "file_size", "secret_scan", "acceptance"])
def test_every_line_of_a_built_in_gate_counts(name: GateName) -> None:
    one = result(name, "✗ a case\nCoverage fell from 99.0% to 97.0%")
    other = result(name, "✗ a case\nCoverage fell from 99.0% to 98.0%")
    assert failure_detail([one]) != failure_detail([other])
    assert failure_detail([one]) != failure_detail([one, other])


@pytest.mark.parametrize("start", ["", "FAIL ", "     Running ", "  --> "])
@pytest.mark.parametrize(
    "unit",
    ["1", " ", "[ ", "a:1:", "/tmp/", "thread '", "-0123456789abcdef", " (", "FAIL a > "],  # noqa: S108
)
def test_a_line_of_a_megabyte_takes_linear_time(start: str, unit: str) -> None:
    line = start + unit * (1_000_000 // len(unit))
    began = time.monotonic()
    clean(line)
    build_excerpt(line)
    detail(line)
    normalise(line)
    assert time.monotonic() - began < 10  # quadratic would take many minutes

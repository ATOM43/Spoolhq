"""The files that a linter's output names."""

import pytest

from spoolhq.services.gates import problem_files

RUFF = """\
F401 [*] `os` imported but unused
 --> src/app/a.py:1:8
  |
1 | import os
  |        ^^
help: Remove unused import: `os`

line-too-long: Line too long (120 > 100)
  --> src/app/b.py:44:101
   |

Found 2 errors.
"""
ESLINT = """\

/work/web/src/a.ts
   1:7   error    'x' is assigned a value but never used  no-unused-vars
  12:10  warning  Unexpected any                          no-explicit-any

/work/web/src/b.ts
  3:1  error  Missing semicolon  semi

✖ 3 problems (2 errors, 1 warning)
"""
MYPY = """\
src/app/a.py:3: error: Incompatible return value type  [return-value]
src/app/a.py:3: note: See the docs
src/app/b.py:9:5: error: Name "y" is not defined  [name-defined]
Found 2 errors in 2 files (checked 4 source files)
"""
TSC = """\
src/a.ts(12,5): error TS2322: Type 'string' is not assignable to type 'number'.
src/b.ts:3:1 - error TS2304: Cannot find name 'z'.
"""
OTHERS = """\
[warn] web/a.ts
Would reformat: src/app/a.py
Diff in /work/src/main.rs:3:
main.go:3:5: undefined: x
src/a.ts:3:1 lint/style/useConst  FIXABLE
"""


@pytest.mark.parametrize(
    ("output", "files"),
    [
        (RUFF, ["src/app/a.py", "src/app/b.py"]),
        (ESLINT, ["/work/web/src/a.ts"] * 2 + ["/work/web/src/b.ts"]),
        (MYPY, ["src/app/a.py", "src/app/b.py"]),
        (TSC, ["src/a.ts", "src/b.ts"]),
        (OTHERS, ["web/a.ts", "src/app/a.py", "/work/src/main.rs", "main.go", "src/a.ts"]),
        ("something is wrong\n", []),
        ("", []),
    ],
    ids=["ruff", "eslint", "mypy", "tsc", "others", "none", "empty"],
)
def test_one_entry_per_problem(output: str, files: list[str]) -> None:
    assert problem_files(output) == files


def test_a_long_line_is_read_in_linear_time() -> None:
    assert problem_files("a:1" * 500_000 + "\n" + " " * 500_000) in ([], ["a"])

"""A stand-in lint/test tool for the gate tests: ``python fake_tool.py <mode> [arg]``.

Modes: pass, fail-test, lint-error, sleep, sleep-with-child <pid file>, flood,
print-env, ansi, marker <file>, append <file> (a line per run), echo-fail <text>, bind [port],
write <path> <text> (a stand-in lock command: writes the file, relative to the folder),
ui-report <from> (a stand-in smoke command: copies the page report to where SpoolHQ asked
for it, and prints what it was asked),
report <from> <to> [exit code] (a stand-in test run writing its coverage report: a copy),
lockfile-integrity <lockfile> [marker] (a stand-in pnpm install: fails like pnpm on a
`resolution:` line with no integrity, or whenever the marker file exists).
Standard library only.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

FAIL_TEST = """\
============================= test session starts ==============================
collected 3 items

tests/test_math.py F.F                                                    [100%]

=================================== FAILURES ===================================
___________________________________ test_add ___________________________________

    def test_add():
>       assert 1 + 1 == 3
E       assert 2 == 3

tests/test_math.py:2: AssertionError
=========================== short test summary info ============================
FAILED tests/test_math.py::test_add - assert 2 == 3
FAILED tests/test_math.py::test_sub - assert 0 == 1
FAILED tests/test_math.py::test_add - assert 2 == 3
========================= 2 failed, 1 passed in 0.01s ==========================
"""


def main() -> int:
    mode = sys.argv[1]
    if mode == "pass":
        print("3 passed")
        return 0
    if mode == "ui-report":
        if asked := os.environ.get("SPOOLHQ_UI_PAGES"):
            print(f"asked: {json.dumps(json.loads(Path(asked).read_text(encoding='utf-8')))}")
            if Path(sys.argv[2]).exists():
                report = Path(sys.argv[2]).read_bytes()
                Path(os.environ["SPOOLHQ_UI_REPORT"]).write_bytes(report)
        else:
            print("asked: nothing")
        return 0
    if mode == "fail-test":
        sys.stdout.write(FAIL_TEST)
        return 1
    if mode == "lint-error":
        print("Checking 4 files")
        print("src/app.py:3:1: error: Name 'x' is not defined  [name-defined]")
        print("Found 1 error in 1 file")
        return 1
    if mode == "sleep":
        print("sleeping", flush=True)
        time.sleep(60)
        return 0
    if mode == "sleep-with-child":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # noqa: S603
        Path(sys.argv[2]).write_text(str(child.pid), encoding="utf-8")
        time.sleep(60)
        return 0
    if mode == "long-fail":
        # 2,000 lines, the failure on line 3.
        lines = ["starting app", "loading data", "ERROR smoke: /api/items returned 500"]
        lines += [f"teardown step {n}" for n in range(1_997)]
        sys.stdout.write("\n".join(lines) + "\n")
        return 1
    if mode == "orphan":
        # A child that outlives this process, in its process group; it holds the pipe.
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # noqa: S603
        Path(sys.argv[2]).write_text(f"{os.getpid()} {child.pid}", encoding="utf-8")
        return int(sys.argv[3]) if len(sys.argv) > 3 else 0
    if mode == "bind":
        # Like `just start <port>`: serve on the last argument, 8000 when none is given.
        port = int(sys.argv[-1]) if len(sys.argv) > 2 else 8000
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
            sock.listen()
            time.sleep(60)
        return 0
    if mode == "exit-soon":
        time.sleep(0.2)
        return 0
    if mode == "flood":
        # 50,002 lines: a header, 49,998 passing, two failures and the summary.
        lines = ["collected 50000 items"]
        lines += [f"tests/test_big.py::test_{n} PASSED" for n in range(20_000)]
        lines.append("FAILED tests/test_big.py::test_first - assert 1 == 2")
        lines += [f"tests/test_big.py::test_more_{n} PASSED" for n in range(29_998)]
        lines.append("FAILED tests/test_big.py::test_second - assert 3 == 4")
        lines.append("2 failed, 49998 passed")
        sys.stdout.write("\n".join(lines) + "\n")
        return 1
    if mode == "print-env":
        for name, value in sorted(os.environ.items()):
            print(f"{name}={value}")
        return 0
    if mode == "ansi":
        sys.stdout.flush()
        sys.stdout.buffer.write(
            b"\x1b[31mFAILED tests/a.py::test_red\x1b[0m - boom\r\nbad \xff byte\r\ndone\r\n"
        )
        return 1
    if mode == "echo-fail":
        print(f"FAILED tests/test_env.py::test_key - got {sys.argv[2]}")
        return 1
    if mode == "marker":
        Path(sys.argv[2]).write_text("ran", encoding="utf-8")
        return 0
    if mode == "append":
        with Path(sys.argv[2]).open("a", encoding="utf-8") as file:
            file.write("ran\n")
        return 0
    if mode == "lockfile-integrity":
        lock = Path(sys.argv[2])
        lines = lock.read_text(encoding="utf-8").splitlines() if lock.is_file() else []
        bad = [line for line in lines if "resolution:" in line and "integrity" not in line]
        if bad or (len(sys.argv) > 3 and Path(sys.argv[3]).exists()):
            print(f"ERR_PNPM_MISSING_TARBALL_INTEGRITY {len(bad)} lockfile entries failed")
            return 1
        print("Lockfile is up to date")
        return 0
    if mode == "lockfile-current":  # pnpm's frozen install: every dependency in the lockfile
        manifest, lock = Path(sys.argv[2]), Path(sys.argv[3])
        locked = lock.read_text(encoding="utf-8") if lock.is_file() else ""
        deps = json.loads(manifest.read_text(encoding="utf-8")).get("dependencies", {})
        if missing := [name for name in deps if name not in locked]:
            print(f"ERR_PNPM_OUTDATED_LOCKFILE {' '.join(missing)}")
            return 1
        return 0
    if mode == "write":
        Path(sys.argv[2]).write_text(sys.argv[3], encoding="utf-8")
        return 0
    if mode == "report":
        Path(sys.argv[3]).write_bytes(Path(sys.argv[2]).read_bytes())
        return int(sys.argv[4]) if len(sys.argv) > 4 else 0
    raise SystemExit(f"unknown mode {mode!r}")


if __name__ == "__main__":
    sys.exit(main())

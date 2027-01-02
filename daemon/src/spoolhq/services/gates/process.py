"""Run one gate command: no shell, output streamed to a capped log, process tree stopped
on timeout and after a normal exit (``tree.py``). ``seconds_alive`` checks a long-running
command keeps running."""

import codecs
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from spoolhq.services.gates.output import clean
from spoolhq.services.gates.tree import STOP_WAIT_S, ProcessTree

OUTPUT_CAP_BYTES = 20_000_000
CANCEL_POLL_S = 0.1
READ_CHUNK = 64 * 1024


@dataclass(frozen=True)
class ProcessResult:
    exit_code: int | None
    """``None`` when the command timed out."""
    timed_out: bool
    output_lines: int
    output_truncated: bool


class _Log:
    """Writes cleaned output to the log until the cap, and counts every line."""

    def __init__(self, file: IO[bytes], cap_bytes: int) -> None:
        self.file = file
        self.cap_bytes = cap_bytes
        self.size = 0
        self.lines = 0
        self.truncated = False
        self.ends_with_newline = True
        self.logged_newline = True  # the log so far ends with a newline (or is empty)
        self.closed = False
        self.lock = threading.Lock()

    def drain(self, pipe: IO[bytes]) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        for chunk in iter(lambda: pipe.readline(READ_CHUNK), b""):
            self.write(clean(decoder.decode(chunk)))
        self.write(clean(decoder.decode(b"", final=True)))

    def write(self, text: str) -> None:
        if not text:
            return
        with self.lock:
            if self.closed:
                return
            self.lines += text.count("\n")
            self.ends_with_newline = text.endswith("\n")
            if self.truncated:
                return
            data = text.encode("utf-8")
            if self.size + len(data) <= self.cap_bytes:
                self.file.write(data)
                self.size += len(data)
                self.logged_newline = self.ends_with_newline
                return
            self.truncated = True
            ending = b"" if self.logged_newline else b"\n"
            cut = f"[output cut at {self.cap_bytes / 1_000_000:g} MB]\n"
            self.file.write(ending + cut.encode("utf-8"))

    def close(self) -> int:
        """Stop writing; returns the number of lines the command printed."""
        with self.lock:
            self.closed = True
            return self.lines + (0 if self.ends_with_newline else 1)


def run_process(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    timeout_s: float,
    log_path: Path,
    cap_bytes: int = OUTPUT_CAP_BYTES,
    cancel: threading.Event | None = None,
) -> ProcessResult:
    """Run ``argv`` with stdin closed and stdout and stderr merged into ``log_path``.

    Setting ``cancel`` stops it as a timeout would. Raises ``OSError`` if the program
    can't start.
    """
    with log_path.open("wb") as file:
        tree = ProcessTree(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        proc = tree.proc
        assert proc.stdout is not None  # noqa: S101 - stdout=PIPE always sets it
        log = _Log(file, cap_bytes)
        reader = threading.Thread(target=log.drain, args=(proc.stdout,), daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout_s
        timed_out = False
        try:
            _wait(proc, deadline, cancel)
        except subprocess.TimeoutExpired:
            timed_out = True
        tree.stop()  # after a normal exit too: a leftover child could hold the pipe
        reader.join(max(deadline - time.monotonic(), STOP_WAIT_S))
        if reader.is_alive():
            # Something outside the tree still holds the pipe: the command didn't finish
            # in time.
            timed_out = True
        lines = log.close()
        if not reader.is_alive():
            proc.stdout.close()
    return ProcessResult(
        exit_code=None if timed_out else proc.returncode,
        timed_out=timed_out,
        output_lines=lines,
        output_truncated=log.truncated,
    )


def seconds_alive(
    argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], hold_s: float
) -> float | None:
    """Start ``argv`` (output discarded) and stop its process tree after ``hold_s``, or what
    is left of it after an early exit.

    Returns how many seconds it ran if it exited before then, else ``None``. Raises
    ``OSError`` if the program can't start.
    """
    started = time.monotonic()
    tree = ProcessTree(argv, cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        tree.proc.wait(timeout=hold_s)
        exited_after: float | None = time.monotonic() - started
    except subprocess.TimeoutExpired:
        exited_after = None
    tree.stop()  # after an early exit too: anything it left behind
    return exited_after


def _wait(proc: "subprocess.Popen[bytes]", deadline: float, cancel: threading.Event | None) -> None:
    """``proc.wait`` until ``deadline``, raising TimeoutExpired then or once ``cancel`` is set."""
    if cancel is None:
        proc.wait(timeout=max(deadline - time.monotonic(), 0))
        return
    while True:
        remaining = deadline - time.monotonic()
        if cancel.is_set() or remaining <= 0:
            raise subprocess.TimeoutExpired(proc.args, 0)
        try:
            proc.wait(timeout=min(remaining, CANCEL_POLL_S))
            return
        except subprocess.TimeoutExpired:
            continue

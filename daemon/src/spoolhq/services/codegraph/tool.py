"""Running Graphify: one command with a timeout, which a cancel stops too.

Always offline: ``GRAPHIFY_BACKEND=none``, an allowlisted environment (no API keys),
argument lists only. On Linux the command is ``bwrap …`` (``sandbox.py``).
"""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from spoolhq.core.agent_policy import allowed_env
from spoolhq.services.codegraph.errors import GraphifyError, Stopped

FULL_TIMEOUT_S = 600.0
UPDATE_TIMEOUT_S = 120.0
ENV_SET = {"GRAPHIFY_BACKEND": "none"}
_ERROR_CHARS = 500
_POLL_S = 0.5


def run(
    command: Sequence[str],
    args: Sequence[str],
    *,
    cwd: Path,
    timeout: float,
    stopped: Callable[[], bool] = lambda: False,
) -> str:
    """Run ``command args``; its stdout and stderr. GraphifyError on failure or timeout and
    Stopped on a cancel, after stopping the whole process tree (Graphify starts AST worker
    processes)."""
    env = allowed_env(os.environ, platform=sys.platform) | ENV_SET
    try:
        proc = subprocess.Popen(  # noqa: S603 - an argument list, no shell
            [*command, *args],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=sys.platform != "win32",
        )
    except OSError as exc:
        raise GraphifyError(f"cannot start graphify: {exc}") from exc
    deadline = time.monotonic() + max(timeout, 1.0)
    try:
        while True:
            try:
                out, _ = proc.communicate(timeout=_POLL_S)
                break
            except subprocess.TimeoutExpired:
                if stopped():
                    raise Stopped from None
                if time.monotonic() > deadline:
                    raise GraphifyError(
                        f"graphify {args[0]} timed out after {timeout:.0f} s"
                    ) from None
    except BaseException:  # Ctrl-C in `spool review` too: the program has a session of its own
        _kill_tree(proc)
        proc.communicate()
        raise
    text = out.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        tail = text.strip()[-_ERROR_CHARS:]
        raise GraphifyError(f"graphify {args[0]} exited with code {proc.returncode}: {tail}")
    return text


def _kill_tree(proc: "subprocess.Popen[bytes]") -> None:
    if sys.platform == "win32":
        subprocess.run(  # noqa: S603 - a fixed argument list
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],  # noqa: S607 - a Windows system tool
            capture_output=True,
            check=False,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    proc.kill()

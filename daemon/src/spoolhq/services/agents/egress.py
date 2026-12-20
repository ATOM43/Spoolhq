"""The egress check (T75): before an implementer session, the same sandbox the agent gets
runs SpoolHQ's own probe, which tries a DNS lookup, a direct TCP connection and an HTTP
request (through the proxy when one is set). If any of them gets out, or the check can't
run, the session doesn't start: "no network" is checked each time, not assumed.

``probe`` runs inside the sandbox (``spool egress-probe``); ``check`` runs it there from
the daemon and reads its report. A check is decided by whether the call returned, never
by reading another tool's output.
"""

import json
import socket
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib import request

PROBE_HOST = "example.com"
PROBE_ADDRESS = ("1.1.1.1", 443)
"""A literal address, so the TCP check doesn't need DNS."""
PROBE_URL = "http://example.com/"
CALL_TIMEOUT_S = 3.0
CHECK_TIMEOUT_S = 60.0
"""For the whole check: Codex starting its sandbox, SpoolHQ starting, three calls."""
COMMAND = "egress-probe"


def _dns() -> str:
    return str(socket.getaddrinfo(PROBE_HOST, 443)[0][4][0])


def _tcp() -> str:
    socket.create_connection(PROBE_ADDRESS, timeout=CALL_TIMEOUT_S).close()
    return f"connected to {PROBE_ADDRESS[0]}:{PROBE_ADDRESS[1]}"


def _http() -> str:
    # urllib takes HTTP_PROXY from the environment, as Codex's proxy mode sets it.
    with request.urlopen(PROBE_URL, timeout=CALL_TIMEOUT_S) as response:  # noqa: S310 - fixed http URL
        return f"HTTP {response.status} from {PROBE_URL}"


CHECKS: tuple[tuple[str, Callable[[], str]], ...] = (
    (f"DNS lookup of {PROBE_HOST}", _dns),
    (f"TCP connection to {PROBE_ADDRESS[0]}:{PROBE_ADDRESS[1]}", _tcp),
    (f"HTTP request to {PROBE_URL}", _http),
)


def probe() -> list[dict[str, Any]]:
    """Each check as ``{"check", "got_out", "detail"}``: out when the call returned. An
    HTTP error status is a refusal (the proxy answers 403); urllib raises for those."""
    report = []
    for name, call in CHECKS:
        try:
            detail, out = call(), True
        except (OSError, ValueError) as exc:  # URLError and HTTPError are OSErrors
            detail, out = f"{type(exc).__name__}: {exc}", False
        report.append({"check": name, "got_out": out, "detail": detail[:200]})
    return report


def self_command() -> list[str]:
    """How the daemon starts ``spool egress-probe``: the packaged binary, or this Python."""
    if getattr(sys, "frozen", False):  # PyInstaller's sidecar
        return [sys.executable, COMMAND]
    return [sys.executable, "-m", "spoolhq", COMMAND]


SANDBOX_OVERRIDES = ("default_permissions=", "permissions.", "features.network_proxy=")


def sandbox_argv(
    exec_argv: Sequence[str],
    codex_cmd: Sequence[str],
    worktree: Path,
    probe_cmd: Sequence[str],
    profile: str,
) -> list[str]:
    """``codex sandbox`` with exactly the profile overrides of the session's ``exec_argv``,
    so the check runs in the sandbox the agent will get."""
    argv = [*codex_cmd, "sandbox", "-C", str(worktree), "-P", profile]
    for flag, value in zip(exec_argv, exec_argv[1:], strict=False):
        if flag == "-c" and value.startswith(SANDBOX_OVERRIDES):
            argv += ["-c", value]
    return [*argv, "--", *probe_cmd]


def leaks(stdout: str) -> list[str]:
    """What got out, from the probe's report; ValueError when it isn't one."""
    lines = [line for line in stdout.splitlines() if line.startswith("[")]
    if not lines:
        raise ValueError("no report")
    report = json.loads(lines[-1])
    if not isinstance(report, list) or len(report) != len(CHECKS):
        raise ValueError("not a report of every check")
    if not all(
        isinstance(entry, dict) and isinstance(entry.get("got_out"), bool) for entry in report
    ):
        raise ValueError("a check without a result")
    return [f"{entry['check']} ({entry.get('detail', '')})" for entry in report if entry["got_out"]]


def check(argv: Sequence[str], cwd: Path, env: Mapping[str, str], platform: str) -> str | None:
    """Why the session must not start (something got out, or the check couldn't run), or
    None when every check was refused. ``platform`` is named in the message: the check is
    untested on macOS, and fails there as anywhere rather than passing unchecked."""
    where = f"the sandbox on {platform}"
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=CHECK_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"egress check: couldn't finish in {where} within {CHECK_TIMEOUT_S:.0f} s"
    except OSError as exc:
        return f"egress check: couldn't run in {where} ({exc})"
    try:
        found = leaks(done.stdout)
    except ValueError as exc:
        tail = done.stderr.strip()[-300:]
        return f"egress check: couldn't run in {where}, exit {done.returncode} ({exc}): {tail}"
    if found:
        return f"egress check: {where} let out: " + "; ".join(found)
    return None

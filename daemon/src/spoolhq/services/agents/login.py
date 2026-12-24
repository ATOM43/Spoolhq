"""Asking an agent CLI about itself (its version, its login), and saying why a login
check failed. A check that gave no usable answer is never reported as "not logged in"
(T115)."""

import re
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from typing import NamedTuple

DETECT_TIMEOUT_S = 15.0
OUTPUT_CHARS = 200
BWRAP_MESSAGE = "bubblewrap is required"
"""Claude Code's own words when its env scrub finds no usable ``bwrap``."""

# Over-matches on purpose: a long path or id in the CLI's output is no loss.
_PRIVATE = re.compile(r"\S*@\S+|\b(?:sk|pk|rk)-\S+|[A-Za-z0-9_+/=.~-]{20,}")


class Probed(NamedTuple):
    returncode: int | None
    """None when the command was stopped at DETECT_TIMEOUT_S."""
    stdout: str
    stderr: str = ""


def probe(argv: Sequence[str], env: Mapping[str, str]) -> Probed | None:
    """What ``argv`` answered in a throwaway folder; None if it can't be started."""
    # In a throwaway folder: `claude auth status` leaves scrub stubs in its cwd.
    try:
        with tempfile.TemporaryDirectory(
            prefix="spoolhq-detect-", ignore_cleanup_errors=True
        ) as cwd:
            completed = subprocess.run(  # noqa: S603 - fixed argument list, no shell
                list(argv),
                cwd=cwd,
                env=dict(env),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=DETECT_TIMEOUT_S,
                check=False,
            )
    except subprocess.TimeoutExpired:
        return Probed(None, "")
    except (OSError, subprocess.SubprocessError):
        return None
    return Probed(completed.returncode, completed.stdout, completed.stderr)


def clean(text: str, secret: str | None = None) -> str:
    """``text`` on one line, at most OUTPUT_CHARS, without ``secret`` or anything that
    looks like a token or an email."""
    if secret:
        text = text.replace(secret, "[removed]")
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return _PRIVATE.sub("[removed]", line)[:OUTPUT_CHARS]


def unchecked(cli: str, probed: Probed | None, secret: str | None = None) -> str:
    """Why ``cli``'s login could not be checked."""
    if probed is None:
        reason = "it could not be started"
    elif probed.returncode is None:
        reason = f"no answer within {DETECT_TIMEOUT_S:.0f} seconds"
    elif BWRAP_MESSAGE in probed.stdout + probed.stderr:
        reason = "it needs a working bubblewrap (bwrap); install or repair it"
    else:
        reason = f"unknown answer (exit {probed.returncode})"
        output = probed.stderr.strip() or probed.stdout.strip()
        # Half a status object could name the account or its organisation.
        if output and not output.startswith(("{", "[")):
            reason += f": {clean(output, secret)}"
    return f"Could not check {cli}'s login: {reason}"

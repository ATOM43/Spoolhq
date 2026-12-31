"""The sandbox Graphify runs in on Linux: it sees ``/usr``, the code read-only, its own output
folder and the program, and has no network. Its own, not the gates': the project's switch for
those doesn't change it (docs/codegraph.md#the-sandbox).
"""

import os
import shutil
import subprocess
from pathlib import Path

from spoolhq.core.bubblewrap import HINT
from spoolhq.core.denied_paths import CREDENTIAL_PATHS
from spoolhq.services.codegraph.errors import NoCodeMap

SYSTEM = ("/bin", "/sbin", "/lib", "/lib32", "/lib64")
"""Links into ``/usr`` on most systems, folders of their own on some, and not all are there."""
PROBE_TIMEOUT_S = 15.0


def wrapped(program: Path, source: Path, out: Path, home: Path) -> list[str]:
    """``bwrap … <program>``, tried once with ``true``. Raises NoCodeMap when the sandbox
    can't start; Graphify then doesn't run at all."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        raise NoCodeMap(f"Graphify's sandbox can't start: `bwrap` is not on PATH. {HINT}")
    prefix = [bwrap, *arguments(program, source, out, home)]
    try:
        done = subprocess.run(  # noqa: S603 - argument list, no shell
            [*prefix, "true"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NoCodeMap(f"Graphify's sandbox can't start: {exc}. {HINT}") from exc
    if done.returncode != 0:
        said = done.stderr.strip() or f"`true` exited with code {done.returncode}"
        raise NoCodeMap(f"Graphify's sandbox can't start: {said}. {HINT}")
    return [*prefix, str(program)]


def arguments(program: Path, source: Path, out: Path, home: Path) -> list[str]:
    """``bwrap``'s arguments up to ``--``; later mounts win."""
    denied = [Path(path).expanduser().resolve() for path in (*CREDENTIAL_PATHS, str(home))]
    if inside := [p for p in denied if p.exists() and p.is_relative_to(source.resolve())]:
        raise NoCodeMap(f"the code's folder contains {inside[0]}, which Graphify may not read")
    args = ["--die-with-parent", "--new-session", "--unshare-all", "--clearenv"]
    env = {"PATH": "/usr/bin:/bin", "HOME": "/tmp", "GRAPHIFY_BACKEND": "none"}  # noqa: S108
    for name, value in env.items():
        args += ["--setenv", name, value]
    args += ["--ro-bind", "/usr", "/usr"]
    for path in SYSTEM:
        if os.path.islink(path):
            args += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            args += ["--ro-bind", path, path]
    args += ["--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache"]
    args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]  # noqa: S108 - its own /tmp
    args += ["--ro-bind", str(source), str(source)]
    git = source / ".git"
    if git.is_dir() and not git.is_symlink():
        # A checkout's own .git: a remote's address there can hold a login. What git ignores
        # by this file isn't mapped, so Graphify keeps that one.
        exclude = str(git / "info" / "exclude")
        args += ["--tmpfs", str(git), "--ro-bind-try", exclude, exclude]
    args += ["--ro-bind", str(program), str(program), "--bind", str(out), str(out)]
    return [*args, "--chdir", str(out), "--"]

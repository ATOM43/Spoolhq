"""The sandbox a project's commands run in (T118).

The agent writes the tests the gates run, so on Linux each command runs under bubblewrap:
the file system is read-only but for the worktree, the project's gate cache and a new
``/tmp``; credential files and ``/run`` are hidden; only installs reach the network.
Every command goes through ``Sandbox.wrap``, which first runs ``true`` with the same
arguments, so a sandbox that can't start is a ``SandboxError`` and never a failing gate.
See ``docs/gates.md#sandbox``.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from spoolhq.core.config import user_cache_dir
from spoolhq.core.denied_paths import (
    CREDENTIAL_PATHS,
    GATE_DENIED_PATHS,
    home_denials,
    tool_logins,
)
from spoolhq.services.gates.command import gate_env
from spoolhq.services.gates.datadir import DATA_DIR_VAR

HINT = (
    "Install bubblewrap: `sudo dnf install bubblewrap` on Fedora, `sudo apt install bubblewrap` "
    "on Debian or Ubuntu. Ubuntu 24.04 also needs an AppArmor profile that lets `bwrap` create "
    "user namespaces"
)
ISOLATE = (
    "--die-with-parent",
    "--unshare-user",
    "--unshare-pid",
    "--unshare-ipc",
    "--unshare-uts",
    "--unshare-cgroup-try",
    "--cap-drop",
    "ALL",
)
RESOLVED = "/run/systemd/resolve"
ENV_REMOVED = ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "CLAUDE_CONFIG_DIR")
CACHE_ENV = {
    "XDG_CACHE_HOME": "cache",
    "XDG_DATA_HOME": "data",
    "XDG_STATE_HOME": "state",
    "PNPM_HOME": "data/pnpm",
    "npm_config_cache": "cache/npm",
    "CARGO_HOME": "data/cargo",
    "GOMODCACHE": "data/gomod",
    "GRADLE_USER_HOME": "data/gradle",
}
"""Where each tool keeps its downloads, inside the project's gate cache."""
AGENT_HOMES = ("PNPM_HOME", "CARGO_HOME")
"""Those of ``CACHE_ENV`` the agent's commands need too, read-only."""
PROBE_TIMEOUT_S = 15.0
CLEANUP_TRIES, CLEANUP_WAIT_S = 20, 0.05

Wrapped = tuple[list[str], dict[str, str]]


class SandboxError(RuntimeError):
    """The sandbox can't start. Not an OSError, which a gate reports as its own failure."""


def gate_cache(project: str) -> Path:
    """``<user cache folder>/spoolhq/gates/<project>``: outside the SpoolHQ home, because
    the agent reads what the install put there."""
    return user_cache_dir() / "spoolhq" / "gates" / project


@dataclass(frozen=True)
class Unsandboxed:
    """Runs a command as it is; ``reason`` says why there is no sandbox."""

    reason: str

    tool_homes: ClassVar[Mapping[str, Path]] = {}

    def allows_network(self, gate: str) -> bool:
        return True

    def problem(self, cwd: Path) -> str | None:
        return None

    @contextmanager
    def wrap(
        self, argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], network: bool
    ) -> Iterator[Wrapped]:
        yield list(argv), dict(env)

    @property
    def stamp(self) -> str:
        return "sandbox: none"

    def record(self) -> dict[str, str]:
        return {"kind": "none", "reason": self.reason}


@dataclass(frozen=True)
class Bubblewrap:
    """Runs a command under ``bwrap``."""

    home: Path
    """The SpoolHQ home."""
    cache: Path
    network: frozenset[str] = frozenset()
    """The gates, besides ``install``, that get the network."""
    write_paths: tuple[Path, ...] = ()
    read_paths: tuple[Path, ...] = ()

    @property
    def tool_homes(self) -> dict[str, Path]:
        """Where the install put what the agent's commands need: the pnpm version the
        project pins, and the crates."""
        return {name: self.cache.resolve() / CACHE_ENV[name] for name in AGENT_HOMES}

    def allows_network(self, gate: str) -> bool:
        return gate == "install" or gate in self.network

    def denied(self, cwd: Path, env: Mapping[str, str]) -> list[Path]:
        """The existing paths a command may not read, symlinks resolved."""
        named = [*CREDENTIAL_PATHS, *GATE_DENIED_PATHS, *home_denials(self.home, cwd)]
        if config := env.get("CLAUDE_CONFIG_DIR"):
            named.append(config)
        paths = dict.fromkeys(Path(name).expanduser().resolve() for name in named)
        return [path for path in paths if os.path.exists(path)]

    def arguments(
        self, cwd: Path, env: Mapping[str, str], tmp: Path, *, network: bool
    ) -> list[str]:
        """``bwrap``'s arguments up to ``--``; later mounts win. Raises SandboxError."""
        root = cwd.resolve()
        denied = self.denied(root, env)
        if inside := [path for path in denied if path.is_relative_to(root)]:
            raise SandboxError(f"{root} contains {inside[0]}, which a gate may not read")
        git = root / ".git"
        if git.is_symlink():  # bwrap can't mount over the link, so a gate could replace it
            raise SandboxError(f"{git} is a symlink, which the sandbox can't protect")
        args = [*ISOLATE, *([] if network else ["--unshare-net"])]
        args += ["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
        args += ["--tmpfs", "/run", "--ro-bind-try", RESOLVED, RESOLVED]
        args += ["--bind", str(tmp.resolve()), "/tmp"]  # noqa: S108 - the sandbox's own /tmp
        for path in denied:
            args += (
                ["--tmpfs", str(path)] if path.is_dir() else ["--ro-bind", "/dev/null", str(path)]
            )
        for path in (p.expanduser().resolve() for p in self.read_paths):
            if os.path.exists(path):
                args += ["--ro-bind", str(path), str(path)]
        writable = [self.cache, root, *(p.expanduser() for p in self.write_paths)]
        if data := env.get(DATA_DIR_VAR):
            writable.append(Path(data))
        for path in (p.resolve() for p in writable):
            args += ["--bind", str(path), str(path)]
        # After the cache's own mount, which would show them again.
        for path in (p.resolve() for p in tool_logins(self.tool_homes)):
            if path.is_file():
                args += ["--ro-bind", "/dev/null", str(path)]
        if git.exists():
            args += ["--ro-bind", str(git), str(git)]
        return [*args, "--chdir", str(root), "--"]

    def environment(self, env: Mapping[str, str]) -> dict[str, str]:
        kept = {name: value for name, value in env.items() if name not in ENV_REMOVED}
        kept |= dict.fromkeys(("TMPDIR", "TMP", "TEMP"), "/tmp")  # noqa: S108 - as above
        cache = self.cache.resolve()
        kept |= {name: str(cache / folder) for name, folder in CACHE_ENV.items()}
        return {**kept, "GIT_OPTIONAL_LOCKS": "0"}

    def problem(self, cwd: Path) -> str | None:
        """Why a command can't run in ``cwd``'s sandbox, or None."""
        try:
            with self.wrap(
                [], cwd=cwd, env=gate_env(os.environ, platform=sys.platform), network=False
            ):
                return None
        except SandboxError as exc:
            return str(exc)

    @contextmanager
    def wrap(
        self, argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], network: bool
    ) -> Iterator[Wrapped]:
        """``argv`` and ``env`` for running it in the sandbox, with a new ``/tmp`` that is
        removed on exit. Raises SandboxError when the sandbox can't start."""
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
            tmp = tempfile.TemporaryDirectory(prefix="spoolhq-gate-", ignore_cleanup_errors=True)
        except OSError as exc:
            raise SandboxError(f"the gate sandbox can't be prepared: {exc}") from exc
        try:
            inside = self.environment(env)
            prefix = [_bwrap(), *self.arguments(cwd, env, Path(tmp.name), network=network)]
            _probe(prefix, inside)
            yield [*prefix, *argv], inside
        finally:
            # A stopped command's last processes can still be writing here for a moment.
            for _ in range(CLEANUP_TRIES):
                tmp.cleanup()
                if not os.path.exists(tmp.name):
                    break
                time.sleep(CLEANUP_WAIT_S)

    @property
    def stamp(self) -> str:
        return f"sandbox: {self.cache.resolve()}"

    def record(self) -> dict[str, str]:
        return {"kind": "bubblewrap"}


Sandbox = Bubblewrap | Unsandboxed


def _bwrap() -> str:
    if found := shutil.which("bwrap"):
        return found
    raise SandboxError(f"the gate sandbox can't start: `bwrap` is not on PATH. {HINT}")


def _probe(prefix: Sequence[str], env: Mapping[str, str]) -> None:
    try:
        done = subprocess.run(  # noqa: S603 - argument list, no shell
            [*prefix, "true"],
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SandboxError(f"the gate sandbox can't start: {exc}. {HINT}") from exc
    if done.returncode != 0:
        said = done.stderr.strip() or f"`true` exited with code {done.returncode}"
        raise SandboxError(f"the gate sandbox can't start: {said}. {HINT}")

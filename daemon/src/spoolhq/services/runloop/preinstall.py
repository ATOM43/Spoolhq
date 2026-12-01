"""Install a fresh worktree's dependencies before the first implement (T55).

The implementer runs the project's lint and tests offline in its sandbox, so they must
find the packages already installed. ``commands.install`` runs here exactly as the
install gate does: outside the sandbox, with the network, its log in the attempt folder.
A stamp in the worktree's own git folder (removed with the worktree, never tracked)
records that it passed, with a hash of the tracked lockfiles, so later attempts and
resumed runs skip it until the command or a lockfile changes.
"""

import hashlib
from pathlib import Path

from spoolhq.services.gates import GateStatus, run_gates
from spoolhq.services.git import run_git
from spoolhq.services.projects import LOCKFILES
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runs import Attempt, AttemptStatus, attempt_dir

STAMP = "spoolhq-installed"
LOG_DIR = "preinstall"
"""``<attempt>/preinstall/install.log``, apart from the gates' own ``install.log``."""


def stamp_path(worktree: Path) -> Path:
    """``<repo>/.git/worktrees/<name>/spoolhq-installed`` for a linked worktree."""
    raw = run_git(["rev-parse", "--git-path", STAMP], worktree).stdout.strip()
    return (worktree / raw).resolve()


def stamp_text(worktree: Path, command: str) -> str:
    """The command, plus the SHA-256 of every tracked lockfile (``LOCKFILES``, at any
    depth: paths and bytes as they are on disk); the bare command when there is none."""
    listed = run_git(["ls-files", "-z"], worktree).check().stdout.split("\0")
    locks = sorted(path for path in listed if path.rsplit("/", 1)[-1] in LOCKFILES)
    digest = hashlib.sha256()
    for path in locks:
        file = worktree / path
        data = file.read_bytes() if file.is_file() and not file.is_symlink() else b""
        digest.update(f"{path}\0{len(data)}\0".encode() + data)
    return f"{command}\n{digest.hexdigest()}" if locks else command


def install_worktree(ctx: RunContext, attempt: Attempt, label: str) -> Ending | None:
    """Run ``commands.install`` unless the stamp says this command already passed here
    with the same lockfiles.

    A failure finishes the attempt and blocks the ticket: no agent edit can fix it.
    """
    command = ctx.project.commands.install
    if not command:
        return None
    stamp = stamp_path(ctx.worktree.path)
    expected = stamp_text(ctx.worktree.path, command)
    if stamp.is_file() and stamp.read_text(encoding="utf-8") == expected:
        return None
    ctx.phase("install", f"{label} · install · {command}", attempt)
    result = run_gates(
        ctx.worktree.path,
        {"install": command},
        ctx.project.gates.timeouts.model_dump(),
        attempt_dir(ctx.workspace, attempt) / LOG_DIR,
        log_root=ctx.workspace.resolve(),
    ).results[0]
    if result.status is GateStatus.PASSED:
        # After install: one that rewrites its lockfile mustn't run again next attempt.
        stamp.write_text(stamp_text(ctx.worktree.path, command), encoding="utf-8")
        return None
    ctx.run_log.finish_attempt(attempt.id, AttemptStatus.ERROR)
    if result.status is GateStatus.TIMED_OUT:
        how = "timed out"
    elif result.exit_code is not None:
        how = f"exited with code {result.exit_code}"
    else:  # it couldn't start: the excerpt says why
        how = f"didn't run ({result.excerpt})"
    reason = f"the install command `{command}` {how} before the first implement"
    return Ending(EndKind.BLOCKED, f"{reason}; fix it in project.yaml or the repository")

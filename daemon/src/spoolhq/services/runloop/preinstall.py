"""Install a fresh worktree's dependencies before the first implement (T55).

The implementer runs the project's lint and tests offline in its sandbox, so they must
find the packages already installed. ``commands.install`` runs here exactly as the
install gate does: in its sandbox, with the network, its log in the attempt folder.
A stamp in the worktree's own git folder (removed with the worktree, never tracked)
records that it passed, with a hash of the tracked lockfiles and manifests, so later
attempts and resumed runs skip it until the command, a lockfile or a manifest changes.
"""

import hashlib
from pathlib import Path

from spoolhq.services.gates import GateResult, GateStatus, Sandbox, exact_command, run_gates
from spoolhq.services.git import run_git
from spoolhq.services.projects import LOCKFILES
from spoolhq.services.projects.manifests import is_manifest
from spoolhq.services.runloop.gitlink import sweep
from spoolhq.services.runloop.lock_commits import is_lockfile, restore, uncommitted
from spoolhq.services.runloop.locking import lacks_recipe, manifest_problem, recover_install
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.retries import Step
from spoolhq.services.runloop.setup import JUSTFILE, setup_of
from spoolhq.services.runs import Attempt, AttemptKind, AttemptStatus, attempt_dir
from spoolhq.services.stack import Setup, find_justfile

STAMP = "spoolhq-installed"
LOG_DIR = "preinstall"
"""``<attempt>/preinstall/install.log``, apart from the gates' own ``install.log``."""


def stamp_path(worktree: Path) -> Path:
    """``<repo>/.git/worktrees/<name>/spoolhq-installed`` for a linked worktree."""
    raw = run_git(["rev-parse", "--git-path", STAMP], worktree).stdout.strip()
    return (worktree / raw).resolve()


def stamp_text(worktree: Path, command: str, sandbox: Sandbox) -> str:
    """The command, the sandbox with its cache (part of what is installed lives there) and,
    if there are any, the SHA-256 of every tracked lockfile and manifest (``LOCKFILES``,
    ``MANIFESTS``, at any depth: paths and bytes as they are on disk). A manifest the
    lockfile doesn't match yet never skips install."""
    listed = run_git(["ls-files", "-z"], worktree).check().stdout.split("\0")
    locks = sorted(
        path for path in listed if path.rsplit("/", 1)[-1] in LOCKFILES or is_manifest(path)
    )
    digest = hashlib.sha256()
    for path in locks:
        file = worktree / path
        data = file.read_bytes() if file.is_file() and not file.is_symlink() else b""
        digest.update(f"{path}\0{len(data)}\0".encode() + data)
    lines = [command, sandbox.stamp, *([digest.hexdigest()] if locks else [])]
    return "\n".join(lines)


def _install(ctx: RunContext, attempt: Attempt, command: str) -> GateResult:
    result = run_gates(
        ctx.worktree.path,
        {"install": command},
        ctx.project.gates.timeouts.model_dump(),
        attempt_dir(ctx.workspace, attempt) / LOG_DIR,
        sandbox=ctx.sandbox,
        log_root=ctx.workspace.resolve(),
    ).results[0]
    sweep(ctx)
    return result


def _nothing_to_install(ctx: RunContext, setup: Setup, command: str) -> str | None:
    """Why the setup ticket's install can't run yet: it is the ticket that writes its recipe."""
    root = ctx.worktree.path
    if not setup.existing:
        return None if (root / JUSTFILE).is_file() else "there is no justfile yet"
    argv = exact_command(command, {"install": command})
    if isinstance(argv, str) or Path(argv[0]).stem.lower() != "just":
        return None  # the user's own
    # Without a justfile here, just would take one from a folder above.
    names = [path.name for path in root.iterdir() if path.is_file()]
    if find_justfile(names) is not None and lacks_recipe(ctx, argv) is None:
        return None
    return "the justfile has no recipe for it yet"


def install_worktree(ctx: RunContext, attempt: Attempt, label: str) -> Step | None:
    """Run ``commands.install`` unless the stamp says this command already passed here
    with the same lockfiles.

    A setup ticket never blocks here: it writes what install runs, so install waits for the
    justfile, in existing code for the recipe, and a failure goes into the implementer's prompt.

    When a manifest the branch changes is what is wrong, the attempt goes on and the agent
    gets that in its prompt (``locking.manifest_problem``, T126). A ``lock`` attempt has no
    agent, and its manifests were checked just before.

    On any other failure, lockfiles that differ from main are restored from main and locked again
    (``locking.recover_install``), and install runs once more. If it still fails, or
    nothing could be restored, the attempt finishes and the ticket blocks: no agent edit
    can fix it, since the agent may not touch a lockfile.
    """
    command = ctx.project.commands.install
    if not command:
        return None
    setup = setup_of(ctx)
    if setup and (why := _nothing_to_install(ctx, setup, command)):
        ctx.phase("install", f"{label} · install · skipped, {why}", attempt)
        ctx.not_installed = ""
        return None
    ctx.not_installed = None
    stamp = stamp_path(ctx.worktree.path)
    expected = stamp_text(ctx.worktree.path, command, ctx.sandbox)
    if stamp.is_file() and stamp.read_text(encoding="utf-8") == expected:
        return None
    ctx.phase("install", f"{label} · install · {command}", attempt)
    before = uncommitted(ctx) if setup else []
    result, restored = _install(ctx, attempt, command), list[str]()
    if setup and result.status is not GateStatus.PASSED:
        ctx.phase("install", f"{label} · install · failed; the agent gets its output", attempt)
        ctx.not_installed = result.excerpt or f"no output ({result.status})"
    if setup:  # one that writes a lockfile, which would count as the agent's edit
        written = [p for p in uncommitted(ctx) if is_lockfile(p) and p not in before]
        restore(ctx, "HEAD", written)
    if ctx.not_installed is not None:
        return None
    if result.status is not GateStatus.PASSED:
        fixable = attempt.kind is not AttemptKind.LOCK
        if fixable and (problem := manifest_problem(ctx)):
            ctx.phase("install", f"{label} · install · failed; the agent gets: {problem}", attempt)
            ctx.not_installed = f"{problem}\n\n{result.excerpt}".strip()
            return None
        restored, step = recover_install(ctx, attempt)
        if step is not None:
            return step
        if restored or stamp_text(ctx.worktree.path, command, ctx.sandbox) != expected:
            ctx.phase("install", f"{label} · install · retry · {command}", attempt)
            result = _install(ctx, attempt, command)
    if result.status is GateStatus.PASSED:
        # After install: one that rewrites its lockfile mustn't run again next attempt.
        stamp.write_text(stamp_text(ctx.worktree.path, command, ctx.sandbox), encoding="utf-8")
        return None
    ctx.run_log.finish_attempt(attempt.id, AttemptStatus.ERROR)
    if result.status is GateStatus.TIMED_OUT:
        how = "timed out"
    elif result.exit_code is not None:
        how = f"exited with code {result.exit_code}"
    else:  # it couldn't start: the excerpt says why
        how = f"didn't run ({result.excerpt})"
    reason = f"the install command `{command}` {how} before the first implement"
    if restored:
        reason += f"; SpoolHQ restored {', '.join(restored)} from main and retried once"
    return Ending(EndKind.BLOCKED, f"{reason}; fix it in project.yaml or the repository")

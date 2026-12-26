"""The agent declares a dependency, SpoolHQ locks it (T97).

The implementer has no network and may not write the package store, so it can't resolve
anything; a lockfile it writes by hand is a forgery that only an integrity check would
catch. So the agent edits manifests only, and this module does the rest, in the
gates' sandbox, with the network:

- ``refuse_lockfiles``: an attempt whose own commits touch a lockfile (``LOCKFILES``) is
  sent back as ``lockfile_edited`` before the gates, the lockfiles put back as they were.
- ``lock_dependencies``: when an attempt changes the dependencies in a manifest, each added
  or changed one must name an exact version; the ``new_dependencies`` policy approves the
  list *before* anything is resolved (a person, or ``merge_policy.new_dependencies: allow``,
  or ``run.unattended_allow`` in unattended mode); then the declared ``commands.lock`` runs
  through the exact-match command path, like a gate, and SpoolHQ commits the lockfiles it
  wrote as its own commit.
- ``recover_install``: an install that fails with lockfiles differing from main gets them
  restored from main, locked again when the manifests changed, and one more try.

The record of each step is the attempt's ``lock`` (``status``: ``lockfile_edited``,
``unpinned``, ``no_lock_command``, ``awaiting_approval``, ``approved``, ``declined``,
``lock_failed``, ``locked``, ``restored``; ``cargo_restored`` from ``cargo_lock``). See
``docs/run-loop.md#dependencies``.
"""

import shlex
from collections.abc import Collection
from pathlib import PurePath
from typing import Any

from spoolhq.services.gates import GateResult, GateStatus, exact_command, try_command
from spoolhq.services.git import conflict_files, run_git
from spoolhq.services.projects import LOCKFILES, MANIFESTS
from spoolhq.services.runloop.dependencies import (
    Change,
    ChangeKey,
    Tree,
    change_key,
    changed_manifests,
    dependency_changes,
    names_one_version,
    unreadable_manifests,
)
from spoolhq.services.runloop.failures import Failure, FailureClass, send_back
from spoolhq.services.runloop.guards import attempt_message, merge_base
from spoolhq.services.runloop.lock_text import (
    PIN_EXAMPLE,
    SETTINGS,
    listed,
    unpinned_message,
    unreadable_message,
)
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runloop.retries import Step
from spoolhq.services.runloop.setup import PLAN, setup_of, setup_plan
from spoolhq.services.runs import Attempt, AttemptKind, AttemptStatus, record_lock

SPOOLHQ_AUTHOR = "SpoolHQ <spoolhq@localhost>"
"""The author of SpoolHQ's own commits on a ticket's branch; the committer stays the user."""
DEFAULT_TIMEOUT_S = 600.0
PROBE_TIMEOUT_S = 30.0
LOCK_EXAMPLE = "`just lock`, a recipe running e.g. `uv lock` and `pnpm install --lockfile-only`"


def _git(ctx: RunContext, *args: str) -> str:
    return run_git(args, ctx.worktree.path).check().stdout


def is_lockfile(path: str) -> bool:
    return path.rsplit("/", 1)[-1] in LOCKFILES


def head(ctx: RunContext) -> str:
    return _git(ctx, "rev-parse", "HEAD").strip()


def spoolhq_commit(
    ctx: RunContext,
    attempt: Attempt,
    paths: list[str],
    what: str,
    *,
    author: str = SPOOLHQ_AUTHOR,
    body: str = "",
) -> str | None:
    """Commit ``paths`` (only those) as SpoolHQ: ``author``, subject ``spool: T12 attempt 3 ·
    <what> by SpoolHQ``, then ``body``. The new sha, or None when nothing changed."""
    if not paths:
        return None
    indexed = set(_git(ctx, "ls-files", "-z", "--", *paths).split("\0"))
    # A path gone from both the index and the disk is already staged as removed.
    present = [p for p in paths if p in indexed or (ctx.worktree.path / p).exists()]
    if present:
        _git(ctx, "add", "-A", "--", *present)
    if run_git(("diff", "--cached", "--quiet"), ctx.worktree.path).returncode == 0:
        return None
    message = f"{attempt_message(ctx.ticket_id, attempt.number)} · {what} by SpoolHQ"
    _git(
        ctx,
        "-c",
        "user.useConfigOnly=true",
        "commit",
        "--no-verify",
        f"--author={author}",
        "-m",
        message,
        *(("-m", body) if body else ()),
    )
    return head(ctx)


def restore(ctx: RunContext, source: str, paths: list[str]) -> None:
    """Make ``paths`` what they are at ``source``: tracked ones restored (removed when
    ``source`` has none), untracked ones deleted."""
    if not paths:
        return
    tracked = set(_git(ctx, "ls-files", "-z", "--", *paths).split("\0"))
    tracked |= set(
        _git(ctx, "ls-tree", "-r", "-z", "--name-only", source, "--", *paths).split("\0")
    )
    restore = [path for path in paths if path in tracked]
    if restore:
        _git(ctx, "restore", f"--source={source}", "--staged", "--worktree", "--", *restore)
    for path in paths:
        if path not in tracked:
            (ctx.worktree.path / path).unlink(missing_ok=True)


def uncommitted(ctx: RunContext) -> list[str]:
    out = _git(ctx, "status", "--porcelain", "-z", "--untracked-files=all")
    return sorted({entry[3:] for entry in out.split("\0") if len(entry) > 3})


# --- the guard ------------------------------------------------------------------------


def edited_lockfiles(ctx: RunContext, start: str) -> list[str]:
    """The lockfiles the commits since ``start`` (this attempt's) add, change or delete. A
    merge commit counts only the files it changes from every parent (``-c``), so taking
    main's lockfile in a conflict resolution is not an edit."""
    # First parent only: main's own commits, brought in by a merge, are never the agent's.
    since = f"{start}..HEAD"
    out = _git(ctx, "log", "--first-parent", "-c", "--format=", "--name-only", "-z", since)
    return sorted({path.strip("\n") for path in out.split("\0") if is_lockfile(path.strip("\n"))})


def refuse_lockfiles(
    ctx: RunContext, attempt: Attempt, start: str, settled: Collection[str] = ()
) -> Step | None:
    """Send the attempt back as ``lockfile_edited`` when it touched a lockfile, after
    putting those lockfiles back as they were at ``start`` in a SpoolHQ commit, so the
    next attempt starts from lockfiles no agent wrote. Those in ``settled`` were put back
    already (``cargo_lock.put_back``)."""
    files = [path for path in edited_lockfiles(ctx, start) if path not in settled]
    if not files:
        return None
    restore(ctx, start, files)
    sha = spoolhq_commit(ctx, attempt, files, "lockfiles restored")
    record_lock(ctx.run_log, attempt, {"status": "lockfile_edited", "files": files, "commit": sha})
    ctx.step("policy", "failed", attempt)
    message = (
        f"Lockfiles are generated by SpoolHQ, never by the agent: you changed {', '.join(files)}, "
        "and SpoolHQ put them back. To add or change a dependency, edit only the manifest "
        f"({', '.join(MANIFESTS)}) with an exact pinned version ({PIN_EXAMPLE}); SpoolHQ "
        "resolves it, writes the lockfile and commits it"
    )
    return send_back(ctx, attempt, message, Failure(FailureClass.LOCKFILE_EDITED, tuple(files)))


# --- approval and locking -------------------------------------------------------------


def approvals(ctx: RunContext) -> dict[ChangeKey, str]:
    """Each dependency change approved in this run (``approved`` or ``locked`` records),
    with who approved it: ``user``, ``merge_policy`` or ``unattended_allow``. What the plan
    approved is decided again each time (``setup_plan``)."""
    found: dict[ChangeKey, str] = {}
    for earlier in ctx.run_log.list_attempts(ctx.run.id):
        lock = earlier.lock or {}
        by = lock.get("approved_by")
        if lock.get("status") in ("approved", "locked") and by and by != PLAN:
            for change in lock.get("dependencies", ()):
                if not change.get("local"):  # else the registry's by that name would pass
                    found[change_key(change)] = by
    return found


def approved_names(ctx: RunContext) -> set[str]:
    """The dependency names approved before locking in this run, which the merge policy
    doesn't ask about a second time."""
    return {name for _, name, after in approvals(ctx) if after is not None}


def unapproved_names(ctx: RunContext) -> list[str] | None:
    """What the setup ticket declares that neither the plan nor a person approved; None for
    every other ticket."""
    plan = setup_plan(ctx)
    if plan is None:
        return None
    approved = plan.approved | approvals(ctx).keys()
    left = [c for c in plan.changes if not c.get("local") and change_key(c) not in approved]
    return sorted(
        {f"{SETTINGS} in {c['manifest']}" if c["name"] == SETTINGS else c["name"] for c in left}
    )


def _granted(ctx: RunContext) -> str | None:
    """Who approves new dependencies without asking: the merge policy's ``allow``, or
    ``run.unattended_allow`` in unattended mode; None when a person must."""
    project = ctx.project
    if project.merge_policy.new_dependencies == "allow":
        return "merge_policy"
    if project.run.unattended and "new_dependencies" in project.run.unattended_allow:
        return "unattended_allow"
    return None


def _hold(
    ctx: RunContext,
    attempt: Attempt,
    base: str,
    changes: list[Change],
    pending: list[Change],
) -> Ending:
    """Wait for a person before anything is resolved: the attempt is ``interrupted`` (it
    never counts) and its record ``awaiting_approval``; ``spool run approve`` starts a
    ``lock`` attempt, ``spool run reject`` a ``pr_changes`` one. Only ``pending`` is asked."""
    record_lock(
        ctx.run_log,
        attempt,
        {"status": "awaiting_approval", "base": base, "dependencies": changes},
    )
    ctx.run_log.finish_attempt(attempt.id, AttemptStatus.INTERRUPTED)
    named = listed(pending)
    label = f"{ctx.ticket_id} attempt {attempt.number}"
    ctx.phase("dependencies", f"{label} · dependencies · awaiting approval: {named}", attempt)
    project, tid = ctx.project.name, ctx.ticket_id
    return Ending(
        EndKind.HELD,
        f"new dependencies need your approval before SpoolHQ resolves them: {named}; "
        f"approve with `spool run approve {project} {tid}` (SpoolHQ then locks them and runs "
        f'the gates) or reject with `spool run reject {project} {tid} --note "..."`',
    )


def _fetched(changes: list[Change]) -> list[Change]:
    """Those that fetch a package: not a removal, nor one inside the repository (T126)."""
    return [c for c in changes if c["after"] is not None and not c.get("local")]


def _unpinned(ctx: RunContext, changes: list[Change]) -> list[Change]:
    tree = Tree(ctx.worktree.path)
    fetched = [c for c in _fetched(changes) if c["name"] != SETTINGS]
    return [change for change in fetched if not names_one_version(tree, change)]


def manifest_problem(ctx: RunContext) -> str | None:
    """What is wrong in a manifest this branch changes, or one left with a merge conflict: a
    failed install that only the agent can put right (T126). None when it is something else."""
    root, base = ctx.worktree.path, merge_base(ctx)
    paths = [*changed_manifests(root, base), *conflict_files(root)]
    if broken := unreadable_manifests(root, paths):
        return unreadable_message(broken)
    unpinned = _unpinned(ctx, dependency_changes(root, base))
    return unpinned_message(unpinned) if unpinned else None


def lock_dependencies(
    ctx: RunContext, attempt: Attempt, base: str, *, before_agent: bool = False
) -> Step | None:
    """When the manifests' dependencies differ between ``base`` and HEAD: check each new
    version is pinned, approve, run ``commands.lock`` with the network and commit the
    lockfiles as SpoolHQ. None when there is nothing to lock or it was locked; otherwise
    the run's next step (held for approval, sent back, or blocked).

    A new stack's setup ticket locks whenever it has a manifest, and what the plan approved
    asks no one (``setup_plan``). With ``before_agent`` a lock command that fails blocks
    instead of being sent back: no agent would start before it runs again."""
    plan = setup_plan(ctx)
    changes = plan.changes if plan else dependency_changes(ctx.worktree.path, base)
    if not changes and not (plan and plan.manifests):
        return None
    if plan and plan.unreadable:
        message = unreadable_message(plan.unreadable)
        failed = tuple(f"unreadable {path}" for path in plan.unreadable)
        return send_back(ctx, attempt, message, Failure(FailureClass.POLICY_DENIED, failed))
    log, label = ctx.run_log, f"{ctx.ticket_id} attempt {attempt.number}"
    fetched = _fetched(changes)
    if unpinned := _unpinned(ctx, changes):
        record_lock(log, attempt, {"status": "unpinned", "dependencies": unpinned})
        message = unpinned_message(unpinned)
        failed = tuple(f"unpinned {change['name']}" for change in unpinned)
        return send_back(ctx, attempt, message, Failure(FailureClass.POLICY_DENIED, failed))
    command = ctx.project.commands.lock
    if not command:
        record_lock(log, attempt, {"status": "no_lock_command", "dependencies": changes})
        log.finish_attempt(attempt.id, AttemptStatus.ERROR)
        return Ending(
            EndKind.BLOCKED,
            f"the agent changed dependencies ({listed(changes)}) and project.yaml declares no "
            f"commands.lock, so nothing may write the lockfiles; declare commands.lock (e.g. "
            f"{LOCK_EXAMPLE}), then unblock the ticket",
        )
    approved = dict.fromkeys(plan.approved if plan else (), PLAN) | approvals(ctx)
    pending = [change for change in fetched if change_key(change) not in approved]
    who = [approved.get(change_key(change), "") for change in fetched]
    by: str | None = PLAN if PLAN in who else who[0] if who else ""
    if pending:
        by = _granted(ctx)
        if by is None:
            # What the plan approved must not become a person's approval with the rest.
            return _hold(ctx, attempt, base, pending if plan else changes, pending)
        how = "merge_policy.new_dependencies: allow" if by == "merge_policy" else ""
        how = how or "run.unattended_allow, without a person"
        text = f"{label} · dependencies · {listed(pending)} approved by {how}"
        ctx.phase("dependencies", text, attempt)
    record = {"approved_by": by, "dependencies": changes}
    return _run_lock(ctx, attempt, command, record, before_agent=before_agent)


def _run_lock(
    ctx: RunContext, attempt: Attempt, command: str, record: dict[str, Any], *, before_agent: bool
) -> Step | None:
    """Run the declared lock command like a gate (argument list, no shell, the gates'
    scrubbed environment and sandbox, the install gate's timeout, with the network) and commit the
    lockfiles it rewrote. It may write nothing but lockfiles; the setup ticket wrote the
    recipe itself, so its agent gets the chance to fix it."""
    setup = setup_of(ctx) is not None
    log, label = ctx.run_log, f"{ctx.ticket_id} attempt {attempt.number}"
    argv = exact_command(command, {"lock": ctx.project.commands.lock})
    if isinstance(argv, str):  # project.yaml validates it, so only a changed setting
        log.finish_attempt(attempt.id, AttemptStatus.ERROR)
        return Ending(EndKind.BLOCKED, f"commands.lock can't run: {argv}")
    ctx.phase("lock", f"{label} · lock · {command}", attempt)
    timeout = ctx.project.gates.command_timeouts().get("install", DEFAULT_TIMEOUT_S)
    result = _run(ctx, command, timeout)
    changed = uncommitted(ctx)
    others = [path for path in changed if not is_lockfile(path)]
    if ctx.flags.cancel.is_set():
        restore(ctx, "HEAD", changed)
        return None  # the caller's next check stops the run
    record |= {"command": command}
    if result.status is not GateStatus.PASSED:
        restore(ctx, "HEAD", changed)
        if recipe := missing_recipe(ctx, argv, result):
            record_lock(log, attempt, record | {"status": "lock_failed", "missing": recipe})
            if setup:
                message = (
                    f"SpoolHQ's lock command `{command}` can't run: there is no justfile with a "
                    f"recipe `{recipe}`; add one that writes only lockfiles"
                )
                failure = Failure(FailureClass.INSTALL, (f"no recipe {recipe}",))
                return send_back(ctx, attempt, message, failure)
            log.finish_attempt(attempt.id, AttemptStatus.ERROR)
            return Ending(
                EndKind.BLOCKED,
                f"SpoolHQ's lock command `{command}` can't run: the justfile has no recipe "
                f"`{recipe}`; declare a `{recipe}` recipe in the justfile (e.g. one running "
                "`uv lock` and `pnpm install --lockfile-only`), or another commands.lock in "
                "project.yaml, then unblock the ticket",
            )
        how = "timed out" if result.status is GateStatus.TIMED_OUT else "failed"
        record_lock(log, attempt, record | {"status": "lock_failed", "excerpt": result.excerpt})
        named = listed(record["dependencies"]) or "none declared"
        message = (
            f"SpoolHQ's lock command `{command}` {how} resolving the dependencies "
            f"({named}); check each name and exact version exists:\n{result.excerpt}"
        )
        if before_agent:
            log.finish_attempt(attempt.id, AttemptStatus.ERROR)
            return Ending(
                EndKind.BLOCKED,
                f"{message}\nNo agent was started. Fix it in {ctx.worktree.path} and commit it "
                "there, or fix commands.lock, then unblock the ticket",
            )
        return send_back(ctx, attempt, message, Failure(FailureClass.INSTALL, ("lock",)))
    if others:
        restore(ctx, "HEAD", changed)
        record_lock(log, attempt, record | {"status": "lock_failed", "files": others})
        message = (
            f"the lock command `{command}` changed files that aren't lockfiles "
            f"({', '.join(others)}); it may only rewrite lockfiles"
        )
        if setup:
            failure = Failure(FailureClass.INSTALL, ("lock writes other files",))
            return send_back(ctx, attempt, message, failure)
        log.finish_attempt(attempt.id, AttemptStatus.ERROR)
        return Ending(EndKind.BLOCKED, message)
    sha = spoolhq_commit(ctx, attempt, changed, "lockfiles")
    record_lock(log, attempt, record | {"status": "locked", "files": changed, "commit": sha})
    done = f"{sha[:7]} ({', '.join(changed)})" if sha else "lockfiles already current"
    ctx.phase("lock", f"{label} · lock · committed by SpoolHQ {done}", attempt)
    return None


def _run(ctx: RunContext, command: str, timeout: float) -> GateResult:
    """``command`` as an install: in the gates' sandbox, with the network."""
    return try_command(
        "install", command, ctx.worktree.path, timeout, ctx.flags.cancel, sandbox=ctx.sandbox
    )


def missing_recipe(ctx: RunContext, argv: list[str], result: GateResult) -> str | None:
    """The recipe a failed ``just <recipe>`` lock command names when ``just --show <recipe>``
    also exits non-zero: decided by exit status, never by reading just's output (627)."""
    if result.exit_code is None or PurePath(argv[0]).stem.lower() != "just":
        return None
    # shortcut: the first non-flag argument is the recipe; a flag taking a value
    # (`--justfile x`) misreads it, so upgrade if a project declares one.
    at = next((i for i, arg in enumerate(argv[1:], 1) if not arg.startswith("-")), None)
    if at is None:
        return None
    probe = shlex.join([*argv[:at], "--show", argv[at]])
    shown = _run(ctx, probe, PROBE_TIMEOUT_S)
    return argv[at] if shown.status is GateStatus.FAILED and shown.exit_code else None


# --- after a person decided -----------------------------------------------------------


def _held(ctx: RunContext) -> Attempt | None:
    """The run's latest attempt waiting for dependency approval, if the last one is."""
    attempts = [a for a in ctx.run_log.list_attempts(ctx.run.id) if a.lock is not None]
    latest = attempts[-1] if attempts else None
    status = (latest.lock or {}).get("status") if latest is not None else None
    return latest if status in ("awaiting_approval", "approved") else None


def lock_approved(ctx: RunContext, attempt: Attempt) -> Step | None:
    """A ``lock`` attempt: lock what the held attempt changed, now approved."""
    held = _held(ctx)
    base = str((held.lock or {}).get("base")) if held is not None else merge_base(ctx)
    return lock_dependencies(ctx, attempt, base)


def _kept(ctx: RunContext, base: str, manifest: str, approved: set[Any]) -> str:
    """The newest commit on the branch (first parent, HEAD back to ``base``) where
    ``manifest`` adds or changes only approved dependencies against ``base``; else ``base``."""
    for sha in _git(ctx, "rev-list", "--first-parent", f"{base}..HEAD").split():
        changes = dependency_changes(ctx.worktree.path, base, sha)
        mine = [c for c in changes if c["manifest"] == manifest and c["after"] is not None]
        if all(change.get("local") or change_key(change) in approved for change in mine):
            return sha
    return base


def settle_declined(ctx: RunContext, attempt: Attempt) -> None:
    """An attempt after a dependency hold that a person rejected: each manifest with a
    declined dependency goes back to its newest state holding only approved ones, in a
    SpoolHQ commit, so no unlocked change stays on the branch and nothing approved earlier
    is lost; the agent gets the person's note."""
    held = _held(ctx)
    lock = (held.lock or {}) if held is not None else {}
    if (
        held is None
        or attempt.kind is AttemptKind.LOCK
        or lock.get("status") != "awaiting_approval"
    ):
        return
    approved = set(approvals(ctx))
    declined = [
        change
        for change in lock.get("dependencies", ())
        if change["after"] is not None
        and not change.get("local")
        and change_key(change) not in approved
    ]
    manifests = sorted({change["manifest"] for change in declined})
    setup, base = setup_of(ctx), str(lock["base"])  # the setup ticket writes them all again
    for manifest in manifests:
        restore(ctx, base if setup else _kept(ctx, base, manifest, approved), [manifest])
    sha = spoolhq_commit(ctx, attempt, manifests, "declined dependencies removed")
    record_lock(ctx.run_log, held, {**lock, "status": "declined", "commit": sha})
    text = f"{ctx.ticket_id} · dependencies · declined {listed(declined)}; put back"
    ctx.phase("dependencies", text, attempt)


# --- recovering a broken lockfile -----------------------------------------------------


def recover_install(ctx: RunContext, attempt: Attempt) -> tuple[list[str], Step | None]:
    """Install failed: restore every lockfile that differs from main (the merge base)
    from main, in a SpoolHQ commit, and lock again when the manifests' dependencies
    differ from main's. The lockfiles restored, and the run's next step when locking
    can't go on (approval, a send-back, a block). Nothing restored and nothing to lock
    means install fails for another reason: ``([], None)``."""
    base = merge_base(ctx)
    differ = _git(ctx, "diff", "--name-only", "--no-renames", "-z", base, "HEAD")
    restored = sorted(path for path in differ.split("\0") if is_lockfile(path))
    if restored:
        restore(ctx, base, restored)
        sha = spoolhq_commit(ctx, attempt, restored, "lockfiles restored from main")
        record_lock(ctx.run_log, attempt, {"status": "restored", "files": restored, "commit": sha})
        text = f"{ctx.ticket_id} attempt {attempt.number} · install · restored from main: "
        ctx.phase("install", text + ", ".join(restored), attempt)
    if not restored and not dependency_changes(ctx.worktree.path, base):
        return [], None
    before_agent = attempt.kind is not AttemptKind.LOCK
    return restored, lock_dependencies(ctx, attempt, base, before_agent=before_agent)

"""Git is SpoolHQ's, never the agent's (T132): the implementer's policy names the git folder
its commands may only read. Before SpoolHQ runs a git command where an agent or a project
command worked, the worktree's ``.git`` is checked, every repository made there since is
taken apart (T133), and what is in the plan's hidden folder is removed (T157). See
``docs/agents.md#git-is-read-only``.
"""

import os
from pathlib import Path

from spoolhq.services.agents import AgentPolicy, UnsafeSandboxError
from spoolhq.services.git import (
    GitError,
    NestedGitError,
    PlanFolderError,
    WorktreeLinkError,
    check_link,
    empty_plan_folder,
    git_folder,
    hide_plan,
    hides_plan,
    remove_new,
    repositories,
    status_entries,
    worktree_link,
)
from spoolhq.services.runloop.model import Ending, EndKind, RunContext, record_phase
from spoolhq.services.runs import (
    Attempt,
    AttemptStatus,
    RunLog,
    record_repositories,
    record_warning,
    recorded_repositories,
)

LISTED = 10
PATH_CHARS = 200


def writing_policy(ctx: RunContext, attempt: Attempt) -> tuple[AgentPolicy, bytes]:
    """The implementer's policy, and the worktree's ``.git`` as it is before the agent starts.
    UnsafeSandboxError when the repository's git folder can't be found.

    The repositories below the root are listed before the run's first agent only: from then on
    the install command may run what an agent wrote, so a later list can't be trusted."""
    try:
        git_dir = git_folder(ctx.worktrees.repo)
    except GitError as exc:
        raise UnsafeSandboxError(f"{exc}, so it can't be kept read-only for the agent") from exc
    policy = AgentPolicy.for_worktree(ctx.worktree.path, ctx.home, git_dir=git_dir)
    link = worktree_link(ctx.worktrees.repo, ctx.worktree.path)
    if recorded_repositories(ctx.run_log, ctx.run.id) is None:
        record_repositories(ctx.run_log, attempt, repositories(ctx.worktree.path))
    return policy, link


def check_after_agent(ctx: RunContext, link: bytes) -> None:
    """Before the first git command after the agent; WorktreeLinkError when none may run."""
    check_link(ctx.worktree.path, link)
    sweep(ctx)


def sweep(ctx: RunContext) -> None:
    """After anything that runs the project's code, before the next git command: remove each
    ``.git`` made since the first agent started, and what is in the plan's folder where the
    worktree hides it. WorktreeLinkError when no git may run there."""
    _sweep(ctx.run_log, ctx.run.id, ctx.worktree.path)


def swept_status(ctx: RunContext, worktree: Path) -> list[str]:
    """``status_entries`` for the format gate, which asks between two project commands."""
    sweep(ctx)
    return status_entries(worktree)


def _sweep(run_log: RunLog, run_id: int, worktree: Path) -> None:
    if written := empty_plan_folder(worktree):
        text = f"removed {_shown(written)}: the plan is SpoolHQ's; what was written there is gone"
        attempts, ticket_id = run_log.list_attempts(run_id), run_log.get_run(run_id).ticket_id
        last = attempts[-1] if attempts else None
        record_phase(run_log, run_id, "git", f"{ticket_id} · git · {text}", last)
        if last is not None:
            record_warning(run_log, last, text)
    _sweep_repositories(run_log, run_id, worktree)
    if hides_plan(worktree):  # also with nothing there: it may have been, for a while
        hide_plan(worktree)


def _sweep_repositories(run_log: RunLog, run_id: int, worktree: Path) -> None:
    before, attempts = recorded_repositories(run_log, run_id), run_log.list_attempts(run_id)
    if before is None:
        if any(attempt.agent_started for attempt in attempts) and (found := repositories(worktree)):
            # A run from before T133: whose they are isn't known.
            raise NestedGitError(f"{_shown(list(found))} may be the agent's")
        return
    removed: list[str] = []
    try:
        removed.extend(remove_new(worktree, before))
    finally:
        if removed:
            last = attempts[-1]
            text = f"removed {_shown(removed)}: a git repository made during the run"
            record_phase(run_log, run_id, "git", f"{last.ticket_id} · git · {text}", last)
            record_warning(run_log, last, f"SpoolHQ {text}; its files stay")


def _shown(paths: list[str]) -> str:
    """For a person: names that aren't UTF-8 or are very long can't be stored as they are."""
    names = [os.fsencode(path).decode("utf-8", "replace")[-PATH_CHARS:] for path in paths[:LISTED]]
    more = f" and {len(paths) - LISTED} more" if len(paths) > LISTED else ""
    return ", ".join(names) + more


def check_worktree(run_log: RunLog, run_id: int, repo: Path, worktree: Path) -> str | None:
    """Before a run goes on, since a crash or a stop can come between an agent's work and the
    check after it: why no git may run in ``worktree``, or None."""
    try:
        worktree_link(repo, worktree)
        _sweep(run_log, run_id, worktree)
    except GitError as exc:
        return _reason(exc)
    return None


def broken_link(ctx: RunContext) -> Ending | None:
    """Blocked when ``check_worktree`` says why."""
    reason = check_worktree(ctx.run_log, ctx.run.id, ctx.worktrees.repo, ctx.worktree.path)
    return Ending(EndKind.BLOCKED, reason) if reason else None


def link_lost(ctx: RunContext, attempt: Attempt | None, exc: WorktreeLinkError) -> Ending:
    """End the attempt, if one runs; what it left isn't committed, since that takes git."""
    ctx.step("policy", "failed", attempt)
    if attempt is not None:
        ctx.run_log.finish_attempt(attempt.id, AttemptStatus.ERROR)
    return Ending(EndKind.BLOCKED, _reason(exc))


def _reason(exc: GitError) -> str:
    if isinstance(exc, PlanFolderError):
        return (
            f"The plan's folder in the worktree can't be cleared: {exc}. SpoolHQ runs no git "
            "command there; delete it and unblock the ticket, or discard it to start again"
        )
    if isinstance(exc, NestedGitError):
        return (
            f"A git repository inside the worktree isn't safe to use: {exc}. SpoolHQ runs no git "
            "command there; put it right and unblock the ticket, or discard it to start again"
        )
    if exc.command:  # hiding the plan again, the one git command here
        return f"The plan can't be kept out of the worktree: {exc}. Put it right and unblock"
    return (
        f"The worktree's .git was changed: {exc}. SpoolHQ runs no git command there; "
        "discard the ticket to start again"
    )

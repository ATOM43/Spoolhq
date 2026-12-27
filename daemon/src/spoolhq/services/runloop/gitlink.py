"""Git is SpoolHQ's, never the agent's (T132): the implementer's policy names the git folder
its commands may only read, and the worktree's ``.git`` is checked before SpoolHQ runs a git
command where an agent worked. See ``docs/agents.md#git-is-read-only``.
"""

from spoolhq.services.agents import AgentPolicy, UnsafeSandboxError
from spoolhq.services.git import GitError, WorktreeLinkError, git_folder, worktree_link
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runs import Attempt, AttemptStatus


def writing_policy(ctx: RunContext) -> tuple[AgentPolicy, bytes]:
    """The implementer's policy, and the worktree's ``.git`` as it is before the agent starts.
    UnsafeSandboxError when the repository's git folder can't be found."""
    try:
        git_dir = git_folder(ctx.worktrees.repo)
    except GitError as exc:
        raise UnsafeSandboxError(f"{exc}, so it can't be kept read-only for the agent") from exc
    commands = ctx.project.commands.for_implementer()
    policy = AgentPolicy.for_worktree(ctx.worktree.path, commands, ctx.home, git_dir=git_dir)
    return policy, worktree_link(ctx.worktrees.repo, ctx.worktree.path)


def broken_link(ctx: RunContext) -> Ending | None:
    """Blocked when ``.git`` isn't the file git wrote. Asked before a run goes on, since a
    crash or a stop can come between an agent's work and the check after it."""
    try:
        worktree_link(ctx.worktrees.repo, ctx.worktree.path)
    except GitError as exc:
        return Ending(EndKind.BLOCKED, _reason(exc))
    return None


def link_lost(ctx: RunContext, attempt: Attempt, exc: WorktreeLinkError) -> Ending:
    """End the attempt; nothing it did is committed, since that takes git."""
    ctx.step("policy", "failed", attempt)
    ctx.run_log.finish_attempt(attempt.id, AttemptStatus.ERROR)
    return Ending(EndKind.BLOCKED, _reason(exc))


def _reason(exc: GitError) -> str:
    return (
        f"The worktree's .git was changed: {exc}. SpoolHQ runs no git command there; "
        "discard the ticket to start again"
    )

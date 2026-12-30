"""SpoolHQ's own commits on a ticket's branch, and putting files back (T97)."""

from spoolhq.services.git import hide_plan, hides_plan, run_git
from spoolhq.services.projects import LOCKFILES, PLAN_DIR
from spoolhq.services.runloop.guards import attempt_message, edited_plan, merge_base
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runs import Attempt, record_warning

SPOOLHQ_AUTHOR = "SpoolHQ <spoolhq@localhost>"
"""The author of SpoolHQ's own commits on a ticket's branch; the committer stays the user."""


def git(ctx: RunContext, *args: str) -> str:
    return run_git(args, ctx.worktree.path).check().stdout


def is_lockfile(path: str) -> bool:
    return path.rsplit("/", 1)[-1] in LOCKFILES


def head(ctx: RunContext) -> str:
    return git(ctx, "rev-parse", "HEAD").strip()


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
    indexed = set(git(ctx, "ls-files", "-z", "--", *paths).split("\0"))
    # A path gone from both the index and the disk is already staged as removed.
    present = [p for p in paths if p in indexed or (ctx.worktree.path / p).exists()]
    if present:
        git(ctx, "add", "-A", "--", *present)
    return _commit_staged(ctx, attempt, what, author, body)


def _commit_staged(
    ctx: RunContext, attempt: Attempt, what: str, author: str = SPOOLHQ_AUTHOR, body: str = ""
) -> str | None:
    if run_git(("diff", "--cached", "--quiet"), ctx.worktree.path).returncode == 0:
        return None
    message = f"{attempt_message(ctx.ticket_id, attempt.number)} · {what} by SpoolHQ"
    git(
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


def take_out_plan(ctx: RunContext, attempt: Attempt) -> None:
    """Undo a committed change to the plan in a worktree that hides it, where the agent can't:
    one a person made on a pull request, say. Everything else is committed already."""
    path = ctx.worktree.path
    if not hides_plan(path):
        return
    if files := [file for file in edited_plan(ctx) if file.startswith(f"{PLAN_DIR}/")]:
        hide_plan(path, merge_base(ctx))
        _commit_staged(ctx, attempt, "plan put back")
        text = f"put back {', '.join(files)}: the plan is SpoolHQ's"
        ctx.phase("commit", f"{ctx.ticket_id} · commit · {text}", attempt)
        record_warning(ctx.run_log, attempt, text)


def restore(ctx: RunContext, source: str, paths: list[str]) -> None:
    """Make ``paths`` what they are at ``source``: tracked ones restored (removed when
    ``source`` has none), untracked ones deleted."""
    if not paths:
        return
    tracked = set(git(ctx, "ls-files", "-z", "--", *paths).split("\0"))
    tracked |= set(git(ctx, "ls-tree", "-r", "-z", "--name-only", source, "--", *paths).split("\0"))
    restore = [path for path in paths if path in tracked]
    if restore:
        git(ctx, "restore", f"--source={source}", "--staged", "--worktree", "--", *restore)
    for path in paths:
        if path not in tracked:
            (ctx.worktree.path / path).unlink(missing_ok=True)


def uncommitted(ctx: RunContext) -> list[str]:
    out = git(ctx, "status", "--porcelain", "-z", "--untracked-files=all")
    return sorted({entry[3:] for entry in out.split("\0") if len(entry) > 3})

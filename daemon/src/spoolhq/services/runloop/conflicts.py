"""The files of a merge with main that still have to be resolved, whichever attempt comes next
(T175): a conflict retry, or one after an unblock, a resume or a failed gate.

Git is asked at the start of every attempt. What it says is also noted on the run until an
attempt passed the check, since an agent that commits the merge itself ends it for git.
See ``docs/run-loop.md#conflict-markers``.
"""

from spoolhq.services.git import conflict_files, unresolved_files
from spoolhq.services.runloop.failures import Failure, FailureClass, reject
from spoolhq.services.runloop.model import Ending, EndKind, RunContext
from spoolhq.services.runs import Attempt, AttemptStatus, EventKind

CONFLICTS = "conflicts"
"""Log-event key: the files to resolve; empty once an attempt resolved them."""


def _noted(ctx: RunContext) -> tuple[str, ...]:
    events = ctx.run_log.events_since(0, run_id=ctx.run.id, limit=100_000)
    found = [e.payload[CONFLICTS] for e in events if CONFLICTS in e.payload]
    return tuple(found[-1]) if found else ()


def _note(ctx: RunContext, files: tuple[str, ...], message: str) -> None:
    payload = {"message": message, CONFLICTS: list(files)}
    ctx.run_log.append_event(ctx.run.id, EventKind.LOG, payload)


def to_resolve(ctx: RunContext) -> tuple[str, ...]:
    """The files with conflicts that no attempt resolved yet."""
    return tuple(sorted({*conflict_files(ctx.worktree.path), *_noted(ctx)}))


def note_open(ctx: RunContext) -> tuple[str, ...]:
    """``to_resolve`` before an attempt's agent starts, noted for the attempts after it."""
    files = to_resolve(ctx)
    if files and files != _noted(ctx):
        _note(ctx, files, "files with conflicts to resolve")
    return files


def check_resolved(ctx: RunContext, attempt: Attempt, conflicted: tuple[str, ...]) -> Ending | None:
    """After an attempt that had conflicts to resolve: nothing unmerged and no marker left, else
    blocked, the attempt failed as ``merge_conflict`` on the files left."""
    left = unresolved_files(ctx.worktree.path, conflicted)
    if not left:
        _note(ctx, (), "the conflicts are resolved")
        return None
    failure = Failure(FailureClass.MERGE_CONFLICT, tuple(left))
    stopped = reject(ctx, attempt, AttemptStatus.CONFLICT, failure)
    return stopped or Ending(EndKind.BLOCKED, f"merge conflict with main in: {', '.join(left)}")

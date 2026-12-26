"""A ``Cargo.lock`` that changed while the agent worked (T128).

``cargo test`` without ``--locked`` rewrites it, for example after the agent added a
dependency on another crate of the repository, so the change alone doesn't mean the agent
edited it. The first ``cargo test`` of a crate creates it (T131). Nothing of it is trusted
either way: SpoolHQ puts the file back, or removes it, in its own commit and the attempt goes
on; ``lock_dependencies`` then writes it when a manifest needs that or there is none.
"""

from spoolhq.services.runloop.guards import merge_base
from spoolhq.services.runloop.lock_commits import git, restore, spoolhq_commit
from spoolhq.services.runloop.locking import edited_lockfiles
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runs import Attempt, record_lock

CARGO_LOCK = "Cargo.lock"
REGULAR = "100644"
PUT_BACK = "cargo_restored"
"""The ``status`` of its lock record."""


def _mode(ctx: RunContext, commit: str, path: str) -> str | None:
    """The mode git has for ``path`` at ``commit``; None when it isn't there."""
    return git(ctx, "ls-tree", "-z", commit, "--", path).partition(" ")[0] or None


def _source(ctx: RunContext, start: str, path: str) -> str:
    """Where the file is taken from: the attempt's start, or main when the attempt merged
    main in, whose newer lockfile must not be lost."""
    if git(ctx, "rev-list", "--first-parent", "--merges", f"{start}..HEAD"):
        base = merge_base(ctx)
        if _mode(ctx, base, path):
            return base
    return start


def put_back(ctx: RunContext, attempt: Attempt, start: str) -> list[str]:
    """Put back each ``Cargo.lock`` the commits since ``start`` changed, and record it: one
    that was added is removed again (T131). One that was deleted or is a link now is left to
    ``refuse_lockfiles``."""
    files = []
    for path in edited_lockfiles(ctx, start):
        before = _mode(ctx, start, path)
        same_kind = _mode(ctx, "HEAD", path) == (before or REGULAR)
        if path.rsplit("/", 1)[-1] == CARGO_LOCK and same_kind:
            files.append(path)
    if not files:
        return []
    undone = git(ctx, "rev-list", "--first-parent", f"{start}..HEAD").split()
    for path in files:
        restore(ctx, _source(ctx, start, path), [path])
    sha = spoolhq_commit(ctx, attempt, files, f"{CARGO_LOCK} put back")
    record = {"status": PUT_BACK, "files": files, "commit": sha, "undone": undone}
    record_lock(ctx.run_log, attempt, record)
    label = f"{ctx.ticket_id} attempt {attempt.number}"
    ctx.phase("lock", f"{label} · lock · put back {', '.join(files)}", attempt)
    return files

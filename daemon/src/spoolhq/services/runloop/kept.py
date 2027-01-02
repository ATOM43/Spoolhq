"""The finished attempts of a cancelled or discarded ticket stay in git (T131), and removing a
run's worktree once its end is recorded (T175).

``keep`` comes before the branch is deleted, so that a failure loses nothing. Work that
wasn't committed isn't kept. See ``docs/git.md#kept-work``.
"""

import logging
from pathlib import Path

from spoolhq.services.git import (
    GitError,
    Worktree,
    WorktreeManager,
    drop_refs,
    keep_branch,
    kept_refs,
)
from spoolhq.services.runs import (
    EventKind,
    How,
    KeptWork,
    Run,
    RunLog,
    RunStatus,
    record_dropped,
    record_kept,
    record_left,
    recorded_kept,
    ticket_events,
)

logger = logging.getLogger(__name__)
KEPT_PER_TICKET = 5


def keep(
    run_log: RunLog,
    manager: WorktreeManager,
    ticket_id: str,
    run_id: int,
    how: How,
    branch: str | None = None,
) -> None:
    """Keep what the ticket's branch has and the default branch lacks, and drop all but the
    ticket's last ``KEPT_PER_TICKET``. Asked again after a failed teardown, it records nothing
    twice."""
    found = keep_branch(manager, ticket_id, run_id, branch)
    if found is None:
        return
    if all(work.ref != found.ref for work in recorded_kept(run_log, ticket_id)):
        record_kept(run_log, run_id, found.ref, found.commit, found.commits, how)
    _drop(run_log, manager.repo, recorded_kept(run_log, ticket_id)[KEPT_PER_TICKET:])


def try_keep(run_log: RunLog, manager: WorktreeManager, run_id: int, tree: Worktree) -> str | None:
    """``keep`` for a cancelled run. Why it failed, if it did; the worktree has to stay then."""
    try:
        keep(run_log, manager, tree.ticket_id, run_id, "cancelled", tree.branch)
    except Exception as exc:
        logger.exception("cannot keep the finished attempts", extra={"run_id": run_id})
        return str(exc) or type(exc).__name__
    return None


def remove(
    run_log: RunLog,
    manager: WorktreeManager,
    run_id: int,
    target: Worktree | str,
    not_kept: str | None = None,
) -> None:
    """Remove the worktree of a run whose end is recorded. What can't be removed stays for the
    ticket's next run (``clear_left``), and a line in the run says what and where. So does all
    of it when its attempts couldn't be kept (``not_kept``)."""
    ticket_id = target.ticket_id if isinstance(target, Worktree) else target
    try:
        if not_kept is None:
            manager.teardown(target)
            return
        what = f"its finished attempts couldn't be kept in git ({not_kept}), so they are still in"
    except Exception as exc:
        logger.exception("cannot remove the worktree", extra={"run_id": run_id})
        what = f"couldn't remove everything ({str(exc) or type(exc).__name__}). Left is"
    text = f"{ticket_id} · {what} {manager.path_for(ticket_id)}. The ticket's next run removes it"
    record_left(run_log, run_id, text, unkept=not_kept is not None)


def clear_left(run_log: RunLog, manager: WorktreeManager, run: Run) -> None:
    """Before ``run`` gets its worktree: remove what an earlier run of the ticket left, its
    attempts kept first. One that still waits for a person is refused by ``create``, as is
    whatever SpoolHQ didn't leave."""
    ticket_id = run.ticket_id
    if all(info.ticket_id != ticket_id for info in manager.list_worktrees()):
        return
    runs = run_log.list_runs(ticket_id=ticket_id, limit=1000)
    last = next((r for r in runs if run_log.list_attempts(r.id)), None)  # an agent was in it
    if last is None:
        steps = ticket_events(run_log, ticket_id, [EventKind.STEP])
        if all(event.payload["step"] != "worktree" for event in steps):
            return
    elif last.status not in (RunStatus.CANCELLED, RunStatus.DONE):
        return
    if last is not None and last.status is RunStatus.CANCELLED:
        keep(run_log, manager, ticket_id, last.id, "cancelled")
    manager.teardown(ticket_id)


def _drop(run_log: RunLog, repo: Path, works: list[KeptWork]) -> None:
    """A ref that can't be removed only takes space, so it stops nothing."""
    for work in works:
        try:
            drop_refs(repo, {work.ref: work.commit})
        except GitError as exc:
            logger.warning("cannot remove kept work", extra={"ref": work.ref, "error": str(exc)})
        else:
            record_dropped(run_log, work.run_id, work.ref)


def forget(run_log: RunLog, repo: Path, ticket_id: str) -> None:
    """The ticket is merged: what earlier runs left isn't needed any more."""
    _drop(run_log, repo, recorded_kept(run_log, ticket_id))


def kept_work(run_log: RunLog, repo: Path) -> list[KeptWork]:
    """The project's kept work that is still in the repository, newest first."""
    there = kept_refs(repo)
    return [work for work in recorded_kept(run_log) if there.get(work.ref) == work.commit]

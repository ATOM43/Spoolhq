"""The finished attempts of a cancelled or discarded ticket stay in git (T131).

``keep`` comes before the branch is deleted, so that a failure loses nothing. Work that
wasn't committed isn't kept. See ``docs/git.md#kept-work``.
"""

import logging
from pathlib import Path

from spoolhq.services.git import GitError, WorktreeManager, drop_refs, keep_branch, kept_refs
from spoolhq.services.runs import (
    How,
    KeptWork,
    RunLog,
    record_dropped,
    record_kept,
    recorded_kept,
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

"""Deleting a project in the daemon: refused while something works on it, and nothing new
starts in it from that check until the end.

The registry marks the project first (``RunRegistry.hold``). Everything that starts work
looks at that mark under the lock it records the work with (``lock.refuse_deleted``), and
the checks here take the same locks: whatever got in before the mark is seen, and whatever
comes after it is refused. What gets deleted is in ``services/deletion``.
"""

from collections.abc import Callable

from spoolhq.services.creation import CreationJobs
from spoolhq.services.deletion import (
    Deleted,
    DeletionRefused,
    Folders,
    check_repo,
    delete_project,
)
from spoolhq.services.runloop.drafting import DraftJobs
from spoolhq.services.runloop.loop import RunLoop
from spoolhq.services.runloop.planning import PlanJobs
from spoolhq.services.runloop.polling import GitHubPoller
from spoolhq.services.runs import RunRegistry
from spoolhq.services.tracker.sync import TrackerSync


class ProjectDeletions:
    def __init__(
        self,
        registry: RunRegistry,
        folders: Folders,
        *,
        loop: RunLoop,
        plans: PlanJobs,
        drafts: DraftJobs,
        creation: CreationJobs,
        github: GitHubPoller,
        tracker: TrackerSync,
        close_streams: Callable[[str], None],
    ) -> None:
        self._registry, self.folders = registry, folders
        self._loop, self._plans, self._drafts = loop, plans, drafts
        self._creation, self._github, self._tracker = creation, github, tracker
        self._close_streams = close_streams

    def _refuse_busy(self, project: str) -> None:
        if self._loop.active(project):
            raise DeletionRefused("Cancel the run first")
        if self._plans.planning(project):
            raise DeletionRefused("Cancel planning first")
        for busy, what in (
            (self._plans.writing_cases(project), "writing the acceptance cases"),
            (self._drafts.drafting(project), "drafting the ticket"),
            (self._creation.running(project) is not None, "creating the project"),
        ):
            if busy:
                raise DeletionRefused(f"Wait until {what} is finished")

    def delete(
        self, project: str, *, delete_repo: bool = False, confirm_name: str | None = None
    ) -> Deleted:
        """Delete ``project``; DeletionRefused, with nothing changed, if it can't be now."""
        if not self._registry.hold(project):
            raise DeletionRefused("The project is already being deleted")
        try:
            # Both work without the locks checked next, and either may start a run.
            self._github.forget(project)
            self._tracker.forget(project)
            self._refuse_busy(project)
            if delete_repo:
                check_repo(project, self.folders, confirm_name)

            def close() -> None:
                self._registry.drop(project)
                self._close_streams(project)

            return delete_project(project, self.folders, delete_repo=delete_repo, close=close)
        finally:
            self._registry.release(project)

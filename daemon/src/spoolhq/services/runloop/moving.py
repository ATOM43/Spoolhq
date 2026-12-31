"""Moving a project's plan in the daemon: like a deletion (``deleting.py``), refused while
something works on the project, and nothing starts in it until the move is over. The steps are
in ``services/moving``."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from spoolhq.services.moving import FIRST, MESSAGE, MoveRefused, Preview, move_plan, preview
from spoolhq.services.projects import run_data_dir
from spoolhq.services.projects.open_move import Place
from spoolhq.services.runloop.deleting import ProjectDeletions
from spoolhq.services.runs import RunLogError, RunRegistry


class PlanMoves:
    def __init__(
        self, registry: RunRegistry, projects_dir: Path, deletions: ProjectDeletions
    ) -> None:
        self._registry, self._projects_dir, self._deletions = registry, projects_dir, deletions

    def preview(self, project: str, to: Place) -> Preview:
        """What ``move`` would do, and why it can't now. Work that is going on comes first."""
        found = preview(project, to, projects_dir=self._projects_dir)
        problem = self._registry.why_held(project) or self._deletions.busy(project)
        return found if problem is None else replace(found, problem=problem)

    def move(self, project: str, to: Place) -> None:
        """Move the plan; MoveRefused, with the plan where it was, if it can't be now."""
        with self._held(project):
            self._deletions.settle(project)
            if what := self._deletions.busy(project):
                raise MoveRefused(what)
            self._move(project, to, MESSAGE)

    def add(self, project: str) -> None:
        """Put the plan of a project that is being created into its repository. The creation
        job asks for it, so nothing else works on the project."""
        with self._held(project):
            self._move(project, "repository", FIRST)

    def _move(self, project: str, to: Place, message: str) -> None:
        folder = self._projects_dir
        run_log = self._registry.open(run_data_dir(project, folder)).run_log
        move_plan(project, to, projects_dir=folder, run_log=run_log, message=message)

    @contextmanager
    def _held(self, project: str) -> Iterator[None]:
        if not self._registry.hold(project, "the plan is being moved"):
            why = self._registry.why_held(project)
            raise MoveRefused(f"The plan can't be moved now: {why}")
        try:
            yield
        except RunLogError as exc:
            raise MoveRefused(str(exc)) from exc
        finally:
            self._registry.release(project)

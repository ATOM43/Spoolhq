"""Moving a project's plan in the daemon: like a deletion (``deleting.py``), refused while
something works on the project, and nothing starts in it until the move is over. The steps are
in ``services/moving``."""

from dataclasses import replace
from pathlib import Path

from spoolhq.services.moving import MoveRefused, Preview, move_plan, preview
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
        if not self._registry.hold(project, "the plan is being moved"):
            why = self._registry.why_held(project)
            raise MoveRefused(f"The plan can't be moved now: {why}")
        try:
            self._deletions.settle(project)
            if what := self._deletions.busy(project):
                raise MoveRefused(what)
            run_log = self._registry.open(run_data_dir(project, self._projects_dir)).run_log
            move_plan(project, to, projects_dir=self._projects_dir, run_log=run_log)
        except RunLogError as exc:
            raise MoveRefused(str(exc)) from exc
        finally:
            self._registry.release(project)

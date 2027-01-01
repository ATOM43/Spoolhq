"""What both directions of a move share: the project, the refusals and the repository."""

import logging
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from spoolhq.services.git import (
    GitError,
    commit_on,
    ensure_clean,
    ensure_no_operation_in_progress,
)
from spoolhq.services.notes import NotesError
from spoolhq.services.projects import Project, ProjectError, run_data_dir
from spoolhq.services.projects.committed import CommittedPlan
from spoolhq.services.projects.errors import PLAN_DIR
from spoolhq.services.projects.open_move import OpenMove, digest
from spoolhq.services.projects.plan import Plan, RepoPlace
from spoolhq.services.runs import RunLog, RunLogError
from spoolhq.services.scheduler import SchedulerError
from spoolhq.services.tickets import BriefListing, TicketError, TicketListing

logger = logging.getLogger(__name__)

WAITS = {"running": "is running", "awaiting_approval": "waits for approval"}


class MoveRefused(Exception):
    """The plan can't be moved, or its move can't be finished; the message says what to do."""


@contextmanager
def refusals() -> Iterator[None]:
    """Errors of the other services as MoveRefused, whose message is for the user."""
    try:
        yield
    except (
        ProjectError,
        TicketError,
        SchedulerError,
        GitError,
        NotesError,
        RunLogError,
        sqlite3.Error,
        OSError,
    ) as exc:
        raise MoveRefused(str(exc)) from exc


@dataclass(frozen=True)
class Job:
    name: str
    projects_dir: Path
    opened: OpenMove | None
    """The move that was cut short and that this one finishes."""
    moved: bool
    """``project.yaml`` says the new place already: only the rest is missing."""
    run_log: RunLog | None = None
    """None for a preview."""

    @property
    def run_data(self) -> Path:
        return run_data_dir(self.name, self.projects_dir)

    def plan_at(self, project: Project, committed: CommittedPlan) -> Plan:
        """The plan in the repository as ``committed`` has it, wherever it counts now."""
        place = RepoPlace(project.repo_path, project.default_branch)
        return Plan(self.run_data, place).at(committed)


def check_tickets(listing: TicketListing, briefs: BriefListing) -> None:
    """MoveRefused for a file that can't be read and for a ticket that something works on."""
    if invalid := [*listing.invalid, *briefs.invalid]:
        raise MoveRefused("\n".join(line for file in invalid for line in file.errors))
    for ticket in listing.tickets:
        if why := WAITS.get(ticket.meta.status):
            raise MoveRefused(f"{ticket.id} {why}. Finish or discard it, then move the plan")


def check_checkout(project: Project) -> None:
    ensure_no_operation_in_progress(project.repo_path)
    ensure_clean(project.repo_path)


def catch_up(project: Project) -> None:
    """With a remote: the default branch is what the remote has."""
    remote = project.git.remote
    if remote is not None:  # commits nothing
        commit_on(project.repo_path, project.default_branch, remote, lambda _: None, "the plan")


def check_foreign(there: Mapping[str, bytes], opened: OpenMove, ours: Mapping[str, bytes]) -> None:
    """MoveRefused for a file in the repository that is neither what the open move knows nor
    what this machine has: someone else changed, added or deleted it."""
    for path in sorted({*there, *opened.files}):
        now = digest(there[path]) if path in there else None
        mine = digest(ours[path]) if path in ours else None
        if now not in (opened.files.get(path), mine):
            raise MoveRefused(
                f"{PLAN_DIR}/{path} was changed in the repository by someone else while the plan "
                "was moving. Make the same change on this machine, or undo it in the repository, "
                "then move the plan again"
            )

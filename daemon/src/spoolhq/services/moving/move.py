"""The way in to both directions, and what a move would do."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from spoolhq.services.moving import back, into
from spoolhq.services.moving.job import Job, MoveRefused, logger, refusals
from spoolhq.services.projects import (
    Project,
    ProjectError,
    list_workspaces,
    load_project,
    plan_in,
    run_data_dir,
)
from spoolhq.services.projects.errors import PLAN_DIR, move_command
from spoolhq.services.projects.folders import project_dir
from spoolhq.services.projects.open_move import MOVE_FILE, Place, read_move
from spoolhq.services.runs import RunLog
from spoolhq.services.scheduler import ticket_files_lock

PLACES: dict[Place, str] = {"repository": "in the repository", "machine": "on this machine"}


@dataclass(frozen=True)
class Preview:
    to: Place
    now: Place
    opened: bool = False
    """A move was cut short; moving again finishes it."""
    files: list[str] = field(default_factory=list)
    """What the commit adds or removes, as paths in the repository."""
    tickets: int = 0
    question: str = ""
    problem: str | None = None
    """Why it can't be done now."""


def _job(name: str, to: Place, projects_dir: Path, run_log: RunLog | None = None) -> Job:
    if not project_dir(name, projects_dir).is_dir():
        raise ProjectError(f"no project {name!r} in {projects_dir}")
    run_data = run_data_dir(name, projects_dir)
    now = _place(run_data)
    opened = read_move(run_data)
    if opened is None and now == to:
        raise MoveRefused(f"The plan of {name!r} is already {PLACES[to]}")
    if opened is not None and opened.to != to:
        raise MoveRefused(
            "Another move of the plan isn't finished. "
            f"Finish it first: {move_command(name, opened.to)}"
        )
    return Job(name, projects_dir, opened, moved=now == to, run_log=run_log)


def _place(run_data: Path) -> Place:
    return "repository" if plan_in(run_data).in_repository else "machine"


def move_plan(
    name: str,
    to: Place,
    *,
    projects_dir: Path,
    run_log: RunLog,
    today: date | None = None,
    message: str = into.MESSAGE,
) -> None:
    """Move the plan of ``name``, or finish a move that was cut short. MoveRefused, with the
    plan where it was, when it can't be done; the same call after a stop goes on from there.
    ``message`` is that of the commit into the repository."""
    with refusals(), ticket_files_lock(run_data_dir(name, projects_dir)):
        job = _job(name, to, projects_dir, run_log)
        if to == "repository":
            into.run(job, run_log, today or datetime.now(UTC).date(), message)
        else:
            back.run(job)
    logger.info("moved the plan", extra={"project": name, "to": to})


def preview(name: str, to: Place, *, projects_dir: Path) -> Preview:
    """What ``move_plan`` would do, without the remote. An unknown project is a ProjectError."""
    if not project_dir(name, projects_dir).is_dir():
        raise ProjectError(f"no project {name!r} in {projects_dir}")
    run_data = run_data_dir(name, projects_dir)
    now = _place(run_data)
    opened = (run_data / MOVE_FILE).exists()
    try:
        with refusals():
            job = _job(name, to, projects_dir)
            if job.moved:
                return Preview(to, now, opened, question=_again(name, projects_dir))
            if to == "repository":
                return _into(job, now)
            return _back(job, now)
    except MoveRefused as exc:
        return Preview(to, now, opened, problem=str(exc))


def _again(name: str, projects_dir: Path) -> str:
    branch = load_project(name, projects_dir=projects_dir).default_branch
    return f"SpoolHQ finishes the move of the plan that was cut short, on {branch}."


def _into(job: Job, now: Place) -> Preview:
    found = into.look(job)
    into.check(job, found)
    project, count = found.project, len(found.approved)
    question = (
        f"SpoolHQ commits the plan to {project.default_branch}: {_tickets(count)}, the spec and "
        "the shared settings. Everyone who can read the repository can read them. If it is "
        "public, that is everyone. If your CI checks or formats every file, exclude "
        f"{PLAN_DIR}/ there.{_pushed(project)}"
    )
    files = [f"{PLAN_DIR}/{path}" for path in sorted(found.files)]
    return Preview("repository", now, job.opened is not None, files, count, question)


def _back(job: Job, now: Place) -> Preview:
    found = back.look(job)
    back.check(job, found)
    committed = found.plan.committed
    paths = committed.files if committed is not None else {}
    count = sum(ticket.meta.status != "draft" for ticket in found.listing.tickets)
    branch = found.project.default_branch
    question = (
        f"SpoolHQ removes {PLAN_DIR}/ from {branch}. Your teammates no longer get the plan, and "
        f"their SpoolHQ asks them to keep a copy.{_pushed(found.project)}"
    )
    if found.gone:
        question = (
            f"The plan is no longer on {branch}. SpoolHQ copies the last one from its history to "
            "this machine and commits nothing."
        )
    files = [] if found.gone else [f"{PLAN_DIR}/{path}" for path in sorted(paths)]
    return Preview("machine", now, job.opened is not None, files, count, question)


def _tickets(count: int) -> str:
    return "1 ticket" if count == 1 else f"{count} tickets"


def _pushed(project: Project) -> str:
    remote = project.git.remote
    return f" The commit is pushed to {remote}." if remote is not None else ""


def finish_open_moves(projects_dir: Path, run_log: Callable[[str], RunLog]) -> None:
    """For the daemon's start: finish every move that was cut short. One that can't be
    finished, for example without a network, stays open, and nothing of its project runs."""
    for workspace in list_workspaces(projects_dir):
        name = workspace.name
        if not (run_data_dir(name, projects_dir) / MOVE_FILE).exists():
            continue
        try:
            with refusals():
                opened = read_move(run_data_dir(name, projects_dir))
                if opened is not None:
                    move_plan(name, opened.to, projects_dir=projects_dir, run_log=run_log(name))
        except (MoveRefused, KeyError) as exc:
            logger.warning(
                "cannot finish moving the plan", extra={"project": name, "error": str(exc)}
            )

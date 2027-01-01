"""The plan moves from this machine into the repository."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date

from spoolhq.services.git import CommitFiles, GitError, push_ticket_tags
from spoolhq.services.git.commit_folder import branch_tips
from spoolhq.services.moving import proof
from spoolhq.services.moving.files import (
    copy_aside,
    drop_copies,
    drop_new_copy,
    keep_copy,
    machine_files,
    own_path,
    read_own,
    to_commit,
)
from spoolhq.services.moving.job import (
    Job,
    MoveRefused,
    catch_up,
    check_checkout,
    check_foreign,
    check_tickets,
)
from spoolhq.services.projects import (
    Plan,
    Project,
    change_plan,
    check_change,
    load_project,
    plan_files,
)
from spoolhq.services.projects.committed import CommittedPlan, read_commit, read_committed
from spoolhq.services.projects.confirmed import CHECK_FIRST, confirm_own_change
from spoolhq.services.projects.cut import cut_settings
from spoolhq.services.projects.errors import FILE_NAME, PLAN_DIR
from spoolhq.services.projects.open_move import digest, end_move, read_move, write_move
from spoolhq.services.projects.stayed import forget_stayed
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.runs import RunLog
from spoolhq.services.tickets import (
    LOCAL_FIELDS,
    Ticket,
    TicketState,
    briefs_of,
    check_approved,
    list_tickets,
    read_states,
    write_states,
)

logger = logging.getLogger(__name__)

MESSAGE = "docs: move SpoolHQ's plan into the repository"
FIRST = "docs: add SpoolHQ's plan"
"""For a project that is being created (T140)."""
EDITED = "docs: edit SpoolHQ's plan"
"""What the user changed after the commit of a move that was cut short."""


@dataclass(frozen=True)
class Found:
    project: Project
    approved: list[Ticket]
    files: dict[str, bytes]
    """Path in ``.spoolhq/`` → what is committed."""
    local: str
    """The machine's ``project.yaml`` afterwards."""


def look(job: Job) -> Found:
    """What would move. Raises when something can't be read or is being worked on."""
    project = load_project(job.name, projects_dir=job.projects_dir)
    listing = list_tickets(job.name, projects_dir=job.projects_dir)
    check_tickets(listing, briefs_of(Plan(job.run_data)))
    read_states(job.run_data)
    files = to_commit(job.name, job.run_data)
    local, shared = cut_settings((read_own(job.run_data, FILE_NAME) or b"").decode("utf-8"))
    files[FILE_NAME] = shared.encode("utf-8")
    approved = [ticket for ticket in listing.tickets if ticket.meta.status != "draft"]
    return Found(project, approved, files, local)


def _all_readable(found: Found) -> Callable[[Plan], None]:
    def check(plan: Plan) -> None:
        check_approved(plan, [ticket.file_name for ticket in found.approved])
        if plan.committed is not None:
            for path in found.files:
                plan.committed.read(path)

    return check


def check(job: Job, found: Found) -> CommittedPlan:
    """Everything that refuses the move without asking the remote; what the default branch
    has in ``.spoolhq/`` now: nothing, or what this move committed before it was cut short."""
    project = found.project
    check_checkout(project)
    now = read_committed(project.repo_path, project.default_branch)
    folders = plan_files(CommitFiles(project.repo_path, now.commit).names(""))
    if folders and not _is_this_move(folders, now, found.files):
        if folders != [PLAN_DIR] or job.opened is None or not now.files:
            raise MoveRefused(
                f"{project.default_branch} already has {folders[0]}/. To use the plan in it, open "
                "the repository as a new project with spool init; or remove that folder first"
            )
        check_foreign(now.files, job.opened, found.files)
    plan = job.plan_at(project, now)
    check_change(job.name, plan, _changes(now, found.files), check=_all_readable(found))
    return now


def _is_this_move(folders: list[str], now: CommittedPlan, files: Mapping[str, bytes]) -> bool:
    """Whether the commit is there although no open move says so: a push that looked failed."""
    there = {path: digest(data) for path, data in now.files.items()}
    return folders == [PLAN_DIR] and there == {path: digest(d) for path, d in files.items()}


def _changes(now: CommittedPlan, files: Mapping[str, bytes]) -> dict[str, bytes | None]:
    return {**dict.fromkeys(now.files), **files}


def run(job: Job, run_log: RunLog, today: date, message: str) -> None:
    if job.moved:
        _finish(job)
        return
    found = look(job)
    now = check(job, found)
    if found.project.git.remote is not None:
        catch_up(found.project)
        now = check(job, found)
    made = bool(now.files)
    undo: list[Callable[[], object]] = [lambda: end_move(job.run_data)]
    try:
        if job.opened is None or not made:
            write_move(job.run_data, "repository", found.files)
        undo.append(lambda: drop_new_copy(job.run_data))
        copy_aside(job.run_data, machine_files(job.run_data))
        done = [ticket for ticket in found.approved if ticket.meta.status == "done"]
        proof.set_tags(job, found.project, now, done, run_log)
        undo.append(_keep_states(job, found))
        commit = _commit(job, found, now, done, today, message)
    except Exception:
        # Once the commit is there, the same call finishes the move instead.
        if not made:
            for step in reversed(undo):
                step()
        raise
    write_move(job.run_data, "repository", found.files)
    _confirm(job, found, commit)
    keep_copy(job.run_data)
    _switch(job, found)
    _finish(job)


def _keep_states(job: Job, found: Found) -> Callable[[], object]:
    """What the committed files don't say; of a done ticket, the tracker's reference."""
    return write_states(
        job.run_data,
        {
            ticket.id: TicketState.model_validate(ticket.meta.model_dump(include={*LOCAL_FIELDS}))
            for ticket in found.approved
        },
    )


def _commit(
    job: Job, found: Found, now: CommittedPlan, done: list[Ticket], today: date, message: str
) -> str:
    """The commit that has the plan: a new one, or the one of a move that was cut short."""
    project = found.project
    sha = change_plan(
        job.name,
        job.plan_at(project, now),
        _changes(now, found.files),
        EDITED if now.files else message,
        remote=project.git.remote,
        check=_all_readable(found),
        also=lambda: proof.notes(job, project, done, today),
    )
    return sha or now.commit


def _confirm(job: Job, found: Found, commit: str) -> None:
    """The user's own values stay confirmed, those of exactly this commit; not values that
    came from someone's repository and still wait for it."""
    if not (job.run_data / CHECK_FIRST).exists():
        committed = read_commit(found.project.repo_path, commit)
        confirm_own_change(job.name, job.plan_at(found.project, committed))


def _switch(job: Job, found: Found) -> None:
    """The moment of the move."""
    write_atomic(own_path(job.run_data, FILE_NAME), found.local)


def _finish(job: Job) -> None:
    project = load_project(job.name, projects_dir=job.projects_dir)
    move = read_move(job.run_data)
    drop_copies(job.name, job.run_data, move.files if move is not None else {})
    (job.run_data / CHECK_FIRST).unlink(missing_ok=True)
    forget_stayed(job.run_data)
    end_move(job.run_data)
    if project.git.remote is not None:
        try:  # a tag set above; the next merge or start tries again
            tip = branch_tips(project.repo_path, project.default_branch)[1]
            push_ticket_tags(project.repo_path, project.git.remote, tip)
        except GitError as exc:
            extra = {"project": job.name, "error": str(exc)}
            logger.warning("cannot push the ticket tags", extra=extra)

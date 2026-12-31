"""What says in the repository that a ticket is done (T138): its tag or its progress note. A
ticket that was finished before the plan moves needs one of them."""

from collections.abc import Collection, Mapping, Sequence
from datetime import date

from spoolhq.services.git import (
    TAG_PREFIX,
    CommitFiles,
    GitError,
    create_tag,
    is_ancestor,
    ticket_tags,
)
from spoolhq.services.moving.job import Job
from spoolhq.services.notes import NO_ENTRIES, bare_note, notes_home
from spoolhq.services.projects import Project
from spoolhq.services.projects.committed import CommittedPlan, read_committed
from spoolhq.services.runs import RunLog
from spoolhq.services.runs.journal import ticket_merge
from spoolhq.services.tickets import Ticket, with_done

NOTE = "Finished before the plan moved into the repository on {date}."


def _unproven(
    job: Job, project: Project, now: CommittedPlan, done: Sequence[Ticket]
) -> list[Ticket]:
    states: Mapping[str, object] = with_done(job.plan_at(project, now), {})
    return [ticket for ticket in done if ticket.id not in states]


def _in_history(project: Project, commit: str, tip: str) -> bool:
    try:
        return is_ancestor(project.repo_path, commit, tip)
    except GitError:  # the commit is gone
        return False


def set_tags(
    job: Job, project: Project, now: CommittedPlan, done: Sequence[Ticket], run_log: RunLog
) -> None:
    """Tag the commit that the run log has for a ticket without a proof, if the default
    branch's history has that commit. A tag of that name elsewhere stays, here or remote."""
    taken: Collection[str] = ticket_tags(project.repo_path).all
    for ticket in _unproven(job, project, now, done):
        merge = ticket_merge(run_log, ticket.id)
        if ticket.id in taken or merge is None or merge.commit_sha is None:
            continue
        if _in_history(project, merge.commit_sha, now.commit):
            create_tag(project.repo_path, f"{TAG_PREFIX}{ticket.id}", merge.commit_sha)


def notes(job: Job, project: Project, done: Sequence[Ticket], on: date) -> dict[str, bytes | None]:
    """A progress note for each ticket that nothing else proves, on top of the default
    branch as it is now: path in the repository → content."""
    now = read_committed(project.repo_path, project.default_branch)
    missing = _unproven(job, project, now, done)
    if not missing:
        return {}
    there = CommitFiles(project.repo_path, now.commit)
    home = notes_home(there)
    files: dict[str, str] = {}
    if there.read(home.progress) is None:
        files[home.progress] = NO_ENTRIES  # else the notes would look like the user's own
    text = NOTE.format(date=on.isoformat())
    for ticket in missing:
        files |= bare_note(ticket.id, ticket.meta.title, text, on, home)
    return {path: content.encode("utf-8") for path, content in files.items()}

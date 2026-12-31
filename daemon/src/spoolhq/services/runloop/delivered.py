"""What the repository says about merged tickets, for the run loop (T138): a ticket that
someone else delivered isn't started, one whose merge is gone from main says so, and the tags
of merged tickets reach the remote. See ``docs/run-loop.md#before-a-ticket-starts``.
"""

import logging
import threading
from collections.abc import Sequence
from pathlib import Path

from spoolhq.services.git import (
    TAG_PREFIX,
    GitError,
    check_push,
    commit_on,
    fetch,
    push_ticket_tags,
    ticket_tags,
    unpushed_tags,
)
from spoolhq.services.git.commit_folder import branch_tips
from spoolhq.services.projects import Project, ProjectError, load_project
from spoolhq.services.runloop import outage
from spoolhq.services.scheduler import TransitionError, apply_transition
from spoolhq.services.tickets import TicketError, load_ticket

logger = logging.getLogger(__name__)

NOT_FRESH = "cannot look whether someone else finished {ticket}: {error}"
GONE = (
    "{ticket} was merged before as {commit}, which isn't in {branch} any more. "
    "Delete the tag {tag}{where} to build it again"
)
NOT_PUSHED = "{tags} on GitHub yet; SpoolHQ tries again after the next merge"


def catch_up_plan(settings: Project) -> str | None:
    """With the plan in the repository and a remote, bring the default branch and the ticket
    tags up to date before a ticket starts. The error when that fails. It waits for the
    network, so never call it with the run loop's lock. OutageError while GitHub is away."""
    repo, branch, remote = settings.repo_path, settings.default_branch, settings.git.remote
    if settings.plan != "repository" or remote is None:
        return None
    try:
        outage.reach(  # commits nothing
            remote, lambda: commit_on(repo, branch, remote, lambda _base: None, "a ticket")
        )
    except GitError as exc:
        return str(exc)
    return None


def before_start(settings: Project) -> str | None:
    """``catch_up_plan`` for a run that a person starts. With the plan on the machine only an
    OutageError counts: the run would need GitHub later, and nobody may be there then."""
    if settings.plan == "repository" or (remote := settings.git.remote) is None:
        return catch_up_plan(settings)
    repo = settings.repo_path
    try:
        check_push(repo, remote)  # a guarded one isn't asked for anything
        outage.reach(remote, lambda: fetch(repo, remote, settings.default_branch))
    except GitError as exc:  # what needs the remote says so itself
        logger.warning("cannot fetch", extra={"project": settings.name, "error": str(exc)})
    return None


def merge_gone(settings: Project, ticket_id: str) -> str | None:
    """Why ``ticket_id``, which isn't done, can't start: it was merged and its commit is no
    longer in the default branch's history, here or on the remote."""
    repo, branch, remote = settings.repo_path, settings.default_branch, settings.git.remote
    if ticket_id not in ticket_tags(repo).all:
        return None
    if settings.plan == "machine" and remote is not None:
        try:  # rare, and what the remote has now decides
            fetch(repo, remote, branch)
        except GitError as exc:
            logger.warning("cannot fetch", extra={"ticket_id": ticket_id, "error": str(exc)})
    tags = ticket_tags(repo)
    tips = [tip for tip in branch_tips(repo, branch) if tip is not None]
    if ticket_id not in tags.all or ticket_id in ticket_tags(repo, merged_into=tips).all:
        return None
    return GONE.format(
        ticket=ticket_id,
        commit=tags.all[ticket_id][:7],
        branch=branch,
        tag=f"{TAG_PREFIX}{ticket_id}",
        where=", also on GitHub," if ticket_id in tags.remote else "",
    )


def merged_meanwhile(settings: Project, ticket_id: str, projects_dir: Path) -> str | None:
    """Why the finished work of a run isn't merged: with the plan in the repository, someone
    else delivered the ticket during the run."""
    if settings.plan != "repository":
        return None
    try:
        ticket = load_ticket(settings.name, ticket_id, projects_dir=projects_dir)
    except TicketError as exc:  # its file is gone from the plan, or broken
        return str(exc)
    done = ticket.meta.status == "done"
    return f"{ticket_id} was delivered by someone else during this run" if done else None


def set_status(project: str, ticket_id: str, status: str, *, projects_dir: Path) -> None:
    """``apply_transition`` for a run. A ticket of a plan in the repository that someone else
    delivered during the run stays done; the run's own record says how the run ended."""
    try:
        apply_transition(project, ticket_id, status, projects_dir=projects_dir)
    except TransitionError:
        ticket = load_ticket(project, ticket_id, projects_dir=projects_dir)
        if not ticket.approved or ticket.meta.status != "done":
            raise


# Tags ---------------------------------------------------------------------------------


def publish_tags(project: Project) -> None:
    """Push every ticket tag that ``git.remote``, if set, lacks. A failure is only logged: the
    commits are already there, the project's page says it, and the next merge tries again."""
    repo, remote = project.repo_path, project.git.remote
    if remote is None:
        return
    try:
        push_ticket_tags(repo, remote, branch_tips(repo, project.default_branch)[1])
    except GitError as exc:
        extra = {"project": project.name, "error": str(exc)}
        logger.warning("cannot push the ticket tags", extra=extra)


def _missing(project: Project) -> list[str]:
    if project.git.remote is None:
        return []
    return unpushed_tags(
        project.repo_path, branch_tips(project.repo_path, project.default_branch)[1]
    )


def tags_problem(project: Project) -> str | None:
    """Which tags the remote still lacks, for the project's page. Never asks the remote."""
    try:
        missing = _missing(project)
    except GitError:
        return None  # the page says elsewhere what is wrong with the repository
    if not missing:
        return None
    if len(missing) == 1:
        return NOT_PUSHED.format(tags=f"The tag of {missing[0]} isn't")
    listed = f"{', '.join(missing[:-1])} and {missing[-1]}"
    return NOT_PUSHED.format(tags=f"The tags of {listed} aren't")


def publish_at_start(projects: Sequence[str], projects_dir: Path) -> threading.Thread:
    """Once, in the background: push the tags that didn't arrive before SpoolHQ stopped. Only
    a project that has some asks its remote."""

    def work() -> None:
        for name in projects:
            try:
                project = load_project(name, projects_dir=projects_dir)
                if project.git.remote is not None and _missing(project):
                    # The remote may have them: pushed by hand, or before T138.
                    fetch(project.repo_path, project.git.remote, project.default_branch)
                    publish_tags(project)
            except (ProjectError, GitError) as exc:
                extra = {"project": name, "error": str(exc)}
                logger.warning("cannot push the ticket tags", extra=extra)
            except Exception:
                logger.exception("cannot push the ticket tags", extra={"project": name})

    thread = threading.Thread(target=work, name="spoolhq-tags", daemon=True)
    thread.start()
    return thread

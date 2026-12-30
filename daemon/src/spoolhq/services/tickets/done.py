"""Which approved tickets of a plan in the repository are done: the repository says it, so it
is the same for everyone who has it (T138).

A ticket is done when its tag points to a commit in the history of the default branch, here or
on the remote as last fetched, or when its progress note is in that branch's commit. The state
file never says it. See ``docs/ticket-format.md``.
"""

from collections.abc import Mapping
from pathlib import Path

from spoolhq.services.git import GitError, ticket_tags
from spoolhq.services.projects import Plan
from spoolhq.services.projects.committed import CommittedPlan, read_commit
from spoolhq.services.tickets.errors import TicketError
from spoolhq.services.tickets.state import TicketState

NOT_DELIVERED = "is done once its tag or its progress note is in {branch}'s history, not before"


def _done(repo: Path, plan: CommittedPlan) -> set[str]:
    commits, notes = [plan.commit], plan.notes
    if plan.remote is not None and plan.remote != plan.commit:
        commits.append(plan.remote)
        notes |= read_commit(repo, plan.remote).notes
    return {*notes, *ticket_tags(repo, merged_into=commits).all}


def check_done(plan: Plan, ticket_id: str) -> None:
    """TicketError unless the repository says that the ticket is done."""
    if plan.place is not None and ticket_id not in with_done(plan, {}):
        raise TicketError(f"{ticket_id} {NOT_DELIVERED.format(branch=plan.place.branch)}")


def with_done(plan: Plan, states: Mapping[str, TicketState]) -> dict[str, TicketState]:
    """``states`` with every done ticket ``done``, whatever they say of it. One git call, and
    two more for a new commit of the remote's."""
    if plan.committed is None or plan.place is None or plan.place.repo is None:
        return dict(states)
    try:
        done = _done(plan.place.repo, plan.committed)
    except GitError as exc:
        raise TicketError(f"cannot tell which tickets are done: {exc}") from exc
    known = {ticket_id: states.get(ticket_id, TicketState()) for ticket_id in done}
    finished = {
        ticket_id: state.model_copy(update={"status": "done"}) for ticket_id, state in known.items()
    }
    return {**states, **finished}

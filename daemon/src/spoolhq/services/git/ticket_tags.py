"""The tags of merged tickets, ``ticket/T04``: this repository's own and the remote's.

``fetch`` keeps the remote's in ``refs/spoolhq/tags/``, so the user's tags never change. A tag
counts from either place. Names come from whoever can push, so only exact ticket ids count.
See ``docs/github.md#tags``.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from spoolhq.core.ids import TICKET_ID_RE, id_key
from spoolhq.services.git.remote import REMOTE_TAGS, push_tags
from spoolhq.services.git.runner import run_git

logger = logging.getLogger(__name__)

TAG_PREFIX = "ticket/"
LOCAL_TAGS = f"refs/tags/{TAG_PREFIX}"
# An annotated tag counts as what it points to.
_FORMAT = "%(refname) %(if)%(*objectname)%(then)%(*objectname)%(else)%(objectname)%(end)"
_told: set[tuple[Path, str, str]] = set()
"""The conflicts already logged: repository, ticket and the remote's commit."""


@dataclass(frozen=True)
class TicketTags:
    """Ticket id → what its tag points to."""

    local: dict[str, str] = field(default_factory=dict)
    remote: dict[str, str] = field(default_factory=dict)
    """As last fetched, and what was pushed since."""

    @property
    def all(self) -> dict[str, str]:
        return {**self.remote, **self.local}


def ticket_tags(repo: Path, *, merged_into: Sequence[str] = ()) -> TicketTags:
    """Every ticket's tag, in one git call; with ``merged_into`` only those that point to a
    commit in the history of one of these commits, which must exist."""
    # shortcut: git walks the history back to the oldest tag on every call; cache by commit and
    # tags once a listing in a very large repository is slow.
    merged = [f"--merged={commit}" for commit in merged_into]
    args = ["for-each-ref", *merged, f"--format={_FORMAT}", LOCAL_TAGS, REMOTE_TAGS]
    tags = TicketTags()
    for line in run_git(args, repo).check().stdout.splitlines():
        ref, _, commit = line.rpartition(" ")
        place, prefix = (
            (tags.local, LOCAL_TAGS) if ref.startswith(LOCAL_TAGS) else (tags.remote, REMOTE_TAGS)
        )
        if TICKET_ID_RE.fullmatch(ticket_id := ref.removeprefix(prefix)):
            place[ticket_id] = commit
    return tags


def unpushed_tags(repo: Path, remote_tip: str | None) -> list[str]:
    """The tickets whose tag the remote lacks although it has the commit. ``remote_tip`` is its
    default branch as last fetched. Never asks the remote."""
    tags = ticket_tags(repo)
    missing = tags.local.keys() - tags.remote.keys()
    if remote_tip is None or not missing:
        return []
    there = ticket_tags(repo, merged_into=[remote_tip]).local
    return sorted(missing & there.keys(), key=id_key)


def push_ticket_tags(repo: Path, url: str, remote_tip: str | None) -> None:
    """Push the ``unpushed_tags``. A tag that the remote has at another commit stays as it is on
    both sides, and is logged once. GitError when one can't be pushed; the others are."""
    tags = ticket_tags(repo)
    for ticket_id, there in tags.remote.items():
        here = tags.local.get(ticket_id, there)
        if here != there and (key := (repo, ticket_id, there)) not in _told:
            _told.add(key)
            logger.warning(
                "the remote has this tag at another commit; both stay as they are",
                extra={"tag": f"{TAG_PREFIX}{ticket_id}", "here": here, "there": there},
            )
    if missing := unpushed_tags(repo, remote_tip):
        push_tags(repo, url, [f"{TAG_PREFIX}{ticket_id}" for ticket_id in missing])

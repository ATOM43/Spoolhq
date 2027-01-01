"""Changing ticket files: several at once, and one only if nobody changed it meanwhile."""

import logging
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from spoolhq.services.projects import (
    ProjectError,
    change_plan,
    edit_lock,
    load_project,
    plan_in,
)
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.tickets.errors import TicketError
from spoolhq.services.tickets.store import (
    Ticket,
    approved_path,
    check_approved,
    drop_leftovers,
    project_run_data,
    ticket_source,
    tickets_dir,
)

logger = logging.getLogger(__name__)


class TicketConflict(TicketError):
    """The ticket changed since the client read it; it is left as it is."""

    def __init__(self, etag: str, ticket: Ticket) -> None:
        super().__init__("the file changed since you loaded it; reload and edit again")
        self.etag = etag
        self.ticket = ticket


def ticket_with_etag(project: str, ticket_id: str, *, projects_dir: Path) -> tuple[Ticket, str]:
    """The ticket and the ETag of the very bytes it was parsed from."""
    source = ticket_source(project, ticket_id, projects_dir=projects_dir)
    return source.parse(), source.etag


def change_if_match(
    project: str, ticket_id: str, if_match: str, change: Callable[[], object], *, projects_dir: Path
) -> str:
    """Call ``change`` only if the ticket's ETag is ``if_match``, under the project's edit
    lock; returns the new ETag. Raises TicketConflict when it differs."""
    with edit_lock(project_run_data(project, projects_dir=projects_dir)):
        source = ticket_source(project, ticket_id, projects_dir=projects_dir)
        if if_match.strip() != source.etag:
            raise TicketConflict(source.etag, source.parse())
        change()
        return ticket_source(project, ticket_id, projects_dir=projects_dir).etag


def commit_ticket(project: str, ticket: Ticket, text: str, *, projects_dir: Path) -> None:
    """Make ``text`` the file of an approved ticket in the repository, as one commit.
    ``ticket`` is as it was read when the edit began: refused when it changed since. Hold the
    project's edit lock, and not ``tickets_lock``: it fetches and pushes."""
    run_data = project_run_data(project, projects_dir=projects_dir)
    path, name = approved_path(ticket.file_name), ticket.file_name
    try:
        remote = load_project(project, projects_dir=projects_dir).git.remote
        # Now, while they still say the same: after the edit they would be another ticket.
        drop_leftovers(run_data)
        change_plan(
            project,
            plan_in(run_data),
            {path: text.encode("utf-8")},
            f"docs: edit {ticket.id}",
            remote=remote,
            seen={path: ticket.source.encode("utf-8")},
            check=lambda plan: check_approved(plan, [name]),
        )
    except ProjectError as exc:
        raise TicketError(str(exc)) from exc


def needs_approval(project: str, *, projects_dir: Path) -> bool:
    """A new ticket can only be a draft: approving it is a change in the repository."""
    return plan_in(project_run_data(project, projects_dir=projects_dir)).in_repository


def ticket_path(project: str, file_name: str, *, projects_dir: Path) -> Path:
    """Where the ticket file ``file_name`` is written: a key for ``replace_all``."""
    return tickets_dir(project, projects_dir=projects_dir) / file_name


def add_ticket_files(project: str, files: Mapping[str, str], *, projects_dir: Path) -> None:
    """Write new ticket files (file name → text), all of them or none."""
    folder = tickets_dir(project, projects_dir=projects_dir)
    folder.mkdir(exist_ok=True)
    written: list[Path] = []
    try:
        for file_name, text in files.items():
            write_atomic(folder / file_name, text)
            written.append(folder / file_name)
    except OSError:
        for path in written:
            path.unlink(missing_ok=True)
        raise


def replace_all(writes: Mapping[Path, str], deletes: Sequence[Path]) -> None:
    """Write and delete every file, or change nothing.

    Each new text is staged as a hidden temp file next to its target (the tickets store
    ignores hidden files); then the old files are moved aside and the staged ones
    renamed into place. Any error restores the old files.
    """
    staged: dict[Path, Path] = {}
    moved: dict[Path, Path] = {}
    placed: list[Path] = []
    try:
        for target, text in writes.items():
            temp = target.with_name(f".{target.name}.plan-tmp")
            staged[target] = temp
            temp.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(text, encoding="utf-8", newline="\n")
        for target in [*writes, *deletes]:
            if target.exists() and target not in moved:
                backup = target.with_name(f".{target.name}.plan-bak")
                target.replace(backup)
                moved[target] = backup
        for target, temp in staged.items():
            temp.replace(target)
            placed.append(target)
    except BaseException:
        for target in placed:
            target.unlink(missing_ok=True)
        for target, backup in moved.items():
            backup.replace(target)
        for temp in staged.values():
            temp.unlink(missing_ok=True)
        raise
    for backup in moved.values():
        try:
            backup.unlink(missing_ok=True)
        except OSError as exc:  # the change is made, and nothing reads a hidden file
            logger.warning("cannot remove a backup", extra={"path": str(backup), "error": str(exc)})

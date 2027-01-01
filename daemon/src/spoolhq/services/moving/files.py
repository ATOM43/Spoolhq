"""The plan's files on this machine, for a move. No link is followed: what it points to would
be committed for everyone, or overwritten."""

import os
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath, PureWindowsPath

from spoolhq.services.git import remove_path
from spoolhq.services.moving.job import MoveRefused
from spoolhq.services.projects.committed import EXTRAS
from spoolhq.services.projects.errors import FILE_NAME, PLAN_DIR
from spoolhq.services.projects.folders import CONTEXT_FILE, SETUP_NAME, TICKETS_DIR
from spoolhq.services.projects.open_move import digest
from spoolhq.services.projects.plan import Plan, is_starter
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.tickets import (
    TicketError,
    approved_path,
    brief_path,
    feature_state,
    parse_brief,
    parse_ticket,
    render_approved,
    tickets_of,
)

COPY = f"{PLAN_DIR}/before-move"
NEW_COPY = f"{COPY}.new"


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def own_path(run_data: Path, name: str) -> Path:
    """``name`` in the workspace; MoveRefused when it or a folder above it is a link."""
    path = run_data
    for part in PurePosixPath(name).parts:
        path /= part
        if _is_link(path):
            raise MoveRefused(f"{path} is a link, and links are not followed. Replace it first")
    return path


def _local(path: str) -> str:
    """Where the file ``path`` of ``.spoolhq/`` in the repository is in the workspace."""
    return f"{PLAN_DIR}/{SETUP_NAME}" if path == SETUP_NAME else path


def read_own(run_data: Path, name: str) -> bytes | None:
    path = own_path(run_data, name)
    return path.read_bytes() if path.exists() else None


def to_commit(name: str, run_data: Path, *, skip_invalid: bool = False) -> dict[str, bytes]:
    """What of the workspace belongs into the repository, but the settings: path in
    ``.spoolhq/`` → content. Drafts don't, and neither does a spec that is the starter or waits
    for the user's confirmation."""
    found: dict[str, bytes] = {}
    plan = Plan(run_data)
    for file_name in plan.ticket_names():
        data = read_own(run_data, f"{TICKETS_DIR}/{file_name}") or b""
        try:
            ticket = parse_ticket(data.decode("utf-8"), file_name)
        except (TicketError, UnicodeDecodeError):
            if skip_invalid:
                continue
            raise
        if ticket.meta.status != "draft":
            found[approved_path(file_name)] = render_approved(ticket).encode("utf-8")
    found |= _approved_briefs(plan, run_data, skip_invalid=skip_invalid)
    for path in (CONTEXT_FILE, *EXTRAS):
        content = read_own(run_data, _local(path))
        if content is None:
            continue
        text = content.decode("utf-8", "replace")
        if path != CONTEXT_FILE or not (plan.spec_unconfirmed or is_starter(text, name)):
            found[path] = content
    return found


def _approved_briefs(plan: Plan, run_data: Path, *, skip_invalid: bool) -> dict[str, bytes]:
    """The briefs of features with an approved ticket. Another one is a draft and stays."""
    listing = tickets_of(plan)
    found = {}
    for name in plan.brief_names():
        data = read_own(run_data, brief_path(name)) or b""
        try:
            brief = parse_brief(data, name)
        except TicketError:
            if skip_invalid:
                continue
            raise
        if feature_state(brief.id, listing.tickets) != "draft":
            found[brief.path] = data
    return found


def drop_copies(name: str, run_data: Path, files: Mapping[str, str]) -> None:
    """Remove the workspace's files that only say what the repository's (path → digest) say."""
    for path, data in to_commit(name, run_data, skip_invalid=True).items():
        if files.get(path) == digest(data):
            own_path(run_data, _local(path)).unlink()


def check_name(path: str) -> None:
    """MoveRefused for a name from the repository that would be another path, or none, on this
    system or another."""
    name = PurePosixPath(path).name
    if not name.isprintable() or PureWindowsPath(name).name != name or set(name) & set('<>:"|?*'):
        raise MoveRefused(f"{PLAN_DIR}/{path!r} can't be a file here. Rename it in the repository")


def place_files(run_data: Path, files: Mapping[str, str]) -> Callable[[], None]:
    """Write files of ``.spoolhq/`` in the repository (path → text) into the workspace; how to
    take that back. After an error nothing is left."""
    before: dict[Path, bytes | None] = {}

    def take_back() -> None:
        for target, data in before.items():
            if data is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(data)

    try:
        for path, text in files.items():
            target = own_path(run_data, _local(path))
            target.parent.mkdir(exist_ok=True)
            before[target] = target.read_bytes() if target.exists() else None
            write_atomic(target, text)
    except BaseException:
        take_back()
        raise
    return take_back


# The copy ---------------------------------------------------------------------------------


def machine_files(run_data: Path) -> dict[str, bytes]:
    """The plan's files in the workspace, drafts and ``project.yaml`` included."""
    names = [f"{TICKETS_DIR}/{name}" for name in Plan(run_data).ticket_names()]
    names += map(brief_path, Plan(run_data).brief_names())
    names += [FILE_NAME, CONTEXT_FILE, *map(_local, EXTRAS)]
    found = {name: read_own(run_data, name) for name in names}
    return {name: data for name, data in found.items() if data is not None}


def copy_aside(run_data: Path, files: Mapping[str, bytes]) -> None:
    """Write the copy beside an earlier one, which ``keep_copy`` replaces."""
    folder = own_path(run_data, PLAN_DIR) / Path(NEW_COPY).name
    drop_new_copy(run_data)
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def drop_new_copy(run_data: Path) -> None:
    folder = run_data / NEW_COPY
    if os.path.lexists(folder):
        remove_path(folder)


def keep_copy(run_data: Path) -> None:
    """The copy is complete, and the plan is about to move."""
    if os.path.lexists(run_data / COPY):
        remove_path(run_data / COPY)
    (run_data / NEW_COPY).rename(run_data / COPY)

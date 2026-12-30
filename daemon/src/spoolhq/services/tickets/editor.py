"""Editing a ticket file in the user's editor, with a backup to restore. An approved ticket in
the repository is edited as a copy (``ApprovedEdit``).

The editor comes from ``$VISUAL`` or ``$EDITOR`` (``nano`` on POSIX, ``notepad`` on
Windows otherwise). The setting is split with ``shlex`` and run as an argument list,
never through a shell, so it cannot run anything but the editor named in it.
"""

import os
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from spoolhq.services.tickets.errors import TicketError, TicketValidationError, source_name
from spoolhq.services.tickets.state import TicketState
from spoolhq.services.tickets.store import (
    Ticket,
    find_ticket_file,
    parse_ticket,
    read_ticket,
    ticket_source,
)

EDITOR_VARIABLES = ("VISUAL", "EDITOR")


def _unquote(arg: str) -> str:
    """Windows ``shlex`` (non-POSIX) keeps quotes around an argument; drop them."""
    if len(arg) >= 2 and arg[0] == arg[-1] and arg[0] in "'\"":
        return arg[1:-1]
    return arg


def editor_command(
    environ: Mapping[str, str] | None = None, *, windows: bool | None = None
) -> list[str]:
    """The editor to run, as an argument list (the file name is added after it)."""
    env = os.environ if environ is None else environ
    is_windows = os.name == "nt" if windows is None else windows
    for variable in EDITOR_VARIABLES:
        value = env.get(variable, "").strip()
        if not value:
            continue
        try:
            # POSIX rules would treat the backslashes of Windows paths as escapes.
            args = shlex.split(value, posix=not is_windows)
        except ValueError as exc:
            raise TicketError(f"cannot read ${variable} ({value!r}): {exc}") from exc
        if is_windows:
            args = [_unquote(arg) for arg in args]
        if args and args[0]:
            return args
    return ["notepad"] if is_windows else ["nano"]


def run_editor(command: list[str], path: Path) -> int:
    """Open ``path`` in ``command`` and wait for it; returns the editor's exit status."""
    executable = shutil.which(command[0])
    if executable is None:
        raise TicketError(f"editor {command[0]!r} not found; set $VISUAL or $EDITOR")
    try:
        result = subprocess.run(  # noqa: S603 - argument list from shlex, no shell
            [executable, *command[1:], str(path)], check=False
        )
    except OSError as exc:
        raise TicketError(f"cannot start the editor {command[0]!r}: {exc}") from exc
    return result.returncode


@dataclass
class TicketEdit:
    """One editing session: the ticket file and a backup of it as it was before."""

    path: Path
    backup: Path
    command: list[str]

    @property
    def name(self) -> str:
        """The file, for messages."""
        return source_name(self.path.name)

    def open_editor(self) -> int:
        """Run the editor on the ticket file; returns its exit status."""
        return run_editor(self.command, self.path)

    def check(self) -> Ticket:
        """Re-validate the edited file; raises TicketValidationError listing every problem."""
        try:
            return read_ticket(self.path)
        except TicketValidationError:
            raise
        except TicketError as exc:
            raise TicketValidationError([str(exc)]) from exc

    def restore(self) -> None:
        """Put the previous version back and drop the backup."""
        os.replace(self.backup, self.path)

    def finish(self) -> None:
        """Keep the edited file and drop the backup."""
        self.backup.unlink(missing_ok=True)


@dataclass
class ApprovedEdit:
    """One editing session for an approved ticket in the repository: a copy of its file in a
    temporary folder. ``scheduler.save_ticket_text`` commits it."""

    path: Path
    opened: Ticket
    """The ticket as it was when the edit began."""
    command: list[str]

    @property
    def name(self) -> str:
        """The file, for messages."""
        return source_name(self.path.name, approved=True)

    def open_editor(self) -> int:
        """Run the editor on the copy; returns its exit status."""
        return run_editor(self.command, self.path)

    def text(self) -> str:
        """The copy's text; TicketValidationError when it isn't UTF-8."""
        try:
            return self.path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise TicketValidationError([f"{self.name}: cannot read {self.path}: {exc}"]) from exc

    def check(self) -> Ticket:
        """Validate the copy; raises TicketValidationError listing every problem."""
        return parse_ticket(self.text(), self.path.name, TicketState())

    def is_changed(self) -> bool:
        """Whether the copy holds an edit that would be lost with it."""
        return not self.path.exists() or self.path.read_bytes() != self.opened.source.encode()

    def finish(self) -> None:
        """Remove the copy."""
        shutil.rmtree(self.path.parent, ignore_errors=True)


def start_edit(
    project: str,
    ticket_id: str,
    *,
    projects_dir: Path,
    environ: Mapping[str, str] | None = None,
) -> TicketEdit | ApprovedEdit:
    """Find the ticket's file (valid or not) and back it up before editing.

    The backup is ``tickets/.<file>.bak``, a hidden file that listing ignores. An approved
    ticket in the repository must be valid; its copy is outside the repository.
    """
    path = find_ticket_file(project, ticket_id, projects_dir=projects_dir)
    command = editor_command(environ)
    if path is None:
        source = ticket_source(project, ticket_id, projects_dir=projects_dir)
        opened = source.parse()
        copy = Path(tempfile.mkdtemp(prefix="spoolhq-edit-")) / source.file_name
        copy.write_bytes(source.data)
        return ApprovedEdit(path=copy, opened=opened, command=command)
    backup = path.with_name(f".{path.name}.bak")
    shutil.copy2(path, backup)
    return TicketEdit(path=path, backup=backup, command=command)

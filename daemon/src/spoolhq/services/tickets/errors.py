"""Ticket errors, in the ``project.yaml`` style: ``tickets/<file>: <field>: <message>``."""

from spoolhq.services.projects import PLAN_DIR
from spoolhq.services.projects import TICKETS_DIR as TICKETS_DIR


class TicketError(Exception):
    """A ticket could not be found, read or saved; the message says why."""


class TicketValidationError(TicketError):
    """A ticket file is invalid; ``errors`` lists every problem, one line each."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors


def source_name(file_name: str, *, approved: bool = False) -> str:
    """``T04-x.md`` -> ``tickets/T04-x.md``, the prefix of every message about the file;
    ``.spoolhq/tickets/T04-x.md`` for an ``approved`` ticket in the repository. That name is
    untrusted, so one with a line break is quoted."""
    name = f"{PLAN_DIR}/{TICKETS_DIR}/{file_name}" if approved else f"{TICKETS_DIR}/{file_name}"
    return name if name.isprintable() or not approved else repr(name)

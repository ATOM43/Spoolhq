"""Tickets: the plan of work derived from a project's spec.

One markdown file per ticket in ``<workspace>/tickets/``, named ``<id>-<slug>.md``:
YAML frontmatter (``TicketMeta``) and a free-form body kept byte for byte. The format
is described in ``docs/ticket-format.md``.
"""

from spoolhq.services.tickets.checklist import parse_done_when, replace_item
from spoolhq.services.tickets.editor import TicketEdit, editor_command, run_editor, start_edit
from spoolhq.services.tickets.errors import TicketError, TicketValidationError
from spoolhq.services.tickets.files import (
    TicketConflict,
    add_ticket_files,
    change_if_match,
    needs_approval,
    replace_all,
    ticket_path,
    ticket_with_etag,
)
from spoolhq.services.tickets.model import (
    ALLOW_DELETIONS,
    MAX_ESTIMATE_H,
    TICKET_STATUSES,
    DoneItem,
    TicketMeta,
    TicketStatus,
    clean_paths,
    glob_problem,
    path_problem,
    path_problems,
    unmatched_globs,
)
from spoolhq.services.tickets.state import DamagedState
from spoolhq.services.tickets.store import (
    InvalidTicket,
    Ticket,
    TicketListing,
    find_ticket_file,
    list_tickets,
    load_ticket,
    parse_ticket,
    project_run_data,
    read_ticket,
    render_ticket,
    save_ticket,
    tickets_dir,
)

__all__ = [
    "DamagedState",
    "ALLOW_DELETIONS",
    "MAX_ESTIMATE_H",
    "TICKET_STATUSES",
    "DoneItem",
    "InvalidTicket",
    "Ticket",
    "TicketConflict",
    "TicketEdit",
    "TicketError",
    "TicketListing",
    "TicketMeta",
    "TicketStatus",
    "TicketValidationError",
    "add_ticket_files",
    "change_if_match",
    "clean_paths",
    "editor_command",
    "find_ticket_file",
    "glob_problem",
    "list_tickets",
    "load_ticket",
    "parse_done_when",
    "needs_approval",
    "parse_ticket",
    "path_problem",
    "path_problems",
    "project_run_data",
    "read_ticket",
    "render_ticket",
    "replace_all",
    "replace_item",
    "run_editor",
    "save_ticket",
    "start_edit",
    "ticket_path",
    "ticket_with_etag",
    "tickets_dir",
    "unmatched_globs",
]

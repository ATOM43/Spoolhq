"""``setup.json``: which ticket sets a new stack up, and the dependencies approved for it.

Written when the plan is approved. It is the only source for that ticket's rules in the run
loop; the ticket's own text never is."""

from pathlib import Path

from pydantic import ValidationError

from spoolhq.services.stack.new_stack import NewStack, Packages

SETUP_FILE = ".spoolhq/setup.json"


class Setup(Packages):
    ticket: str

    @classmethod
    def of(cls, stack: NewStack, ticket: str) -> "Setup":
        return cls(ticket=ticket, languages=stack.languages, dependencies=stack.dependencies)


def read_setup(workspace: Path) -> Setup | None:
    """None without the file, or when it isn't one SpoolHQ would write: then no ticket has
    special rules."""
    try:
        return Setup.model_validate_json((workspace / SETUP_FILE).read_bytes())
    except (OSError, ValidationError):
        return None

"""``setup.json``: which ticket sets a new stack up, and the dependencies approved for it.

Written when the plan is approved, and part of the plan: with ``plan: repository`` it is in
``.spoolhq/`` there. It is the only source for that ticket's rules in the run
loop; the ticket's own text never is."""

from pathlib import Path

from pydantic import ValidationError

from spoolhq.services.projects import ProjectError, plan_in
from spoolhq.services.projects.folders import SETUP_NAME
from spoolhq.services.stack.new_stack import NewStack, Packages

SETUP_FILE = f".spoolhq/{SETUP_NAME}"


class Setup(Packages):
    ticket: str

    @classmethod
    def of(cls, stack: NewStack, ticket: str) -> "Setup":
        return cls(ticket=ticket, languages=stack.languages, dependencies=stack.dependencies)

    def as_text(self) -> str:
        return self.model_dump_json(indent=2) + "\n"


def read_setup(workspace: Path) -> Setup | None:
    """None without the file, or when it isn't one SpoolHQ would write: then no ticket has
    special rules."""
    try:
        committed = plan_in(workspace).committed
        if committed is None:
            return Setup.model_validate_json((workspace / SETUP_FILE).read_bytes())
        data = committed.read(SETUP_NAME)
        return None if data is None else Setup.model_validate_json(data)
    except (OSError, ProjectError, ValidationError):
        return None

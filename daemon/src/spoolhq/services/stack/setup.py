"""``setup.json``: which ticket sets a stack up, and the dependencies approved for it.

Written when the plan is approved, and part of the plan: with ``plan: repository`` it is in
``.spoolhq/`` there. It is the only source for that ticket's rules in the run
loop; the ticket's own text never is."""

import json
from pathlib import Path

from pydantic import ValidationError

from spoolhq.services.projects import Commands, ProjectError, confirmed_values, plan_in
from spoolhq.services.projects.folders import SETUP_NAME
from spoolhq.services.stack.existing import SETUP_COMMANDS
from spoolhq.services.stack.new_stack import NewStack, Packages

SETUP_FILE = f".spoolhq/{SETUP_NAME}"


class Setup(Packages):
    ticket: str
    existing: bool = False
    """The code was there before: only what differs from it is asked about."""

    @classmethod
    def of(cls, stack: NewStack, ticket: str, *, existing: bool = False) -> "Setup":
        return cls(
            ticket=ticket,
            languages=stack.languages,
            dependencies=stack.dependencies,
            existing=existing,
        )

    def as_text(self) -> str:
        return self.model_dump_json(indent=2, exclude_defaults=True) + "\n"


def confirmed_setup(workspace: Path) -> Setup | None:
    """``read_setup`` for a run: of a plan in the repository, what the user confirmed. Someone
    may push another list of packages while the ticket runs."""
    if not plan_in(workspace).in_repository:
        return read_setup(workspace)
    values = confirmed_values(workspace) or {}
    try:
        return Setup.model_validate_json(json.dumps(values.get(SETUP_NAME)))
    except ValidationError:
        return None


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


def waiting_commands(setup: Setup, commands: Commands) -> list[str]:
    """The commands that do nothing before ``setup``'s ticket is merged."""
    # shortcut: a `just lint` that was set before the plan counts too. Keep the names in
    # setup.json if that comes up.
    return [name for name in SETUP_COMMANDS if getattr(commands, name) == f"just {name}"]

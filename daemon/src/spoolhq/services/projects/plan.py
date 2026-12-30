"""A project's plan: its settings, the spec and the tickets, wherever they live.

``Plan`` hands out the files' bytes and says where they are. Only ``services/tickets`` turns
tickets into objects, and only this package turns ``project.yaml`` into settings.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from spoolhq.services.projects import yaml_io
from spoolhq.services.projects.errors import FILE_NAME
from spoolhq.services.projects.folders import CONTEXT_FILE, TICKETS_DIR, run_data_dir

CONTEXT_TEMPLATE = """\
# {name}

The spec for this project. SpoolHQ's planner reads this file to draft the tickets.

## Objective

What to build, and why, in a few sentences.

## Background

What exists already, who it is for, and anything the reader needs to know first.

## Requirements

- What it must do.
- Constraints: stack, platforms, performance, security.

## Deliverables

- What is handed over when the work is done (code, docs, tests, releases).
"""


def _universal(text: str) -> str:
    """``text`` with the line endings ``Path.read_text`` gives."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


@dataclass(frozen=True)
class Plan:
    """The plan of one project. Reading a file raises OSError when it can't be read."""

    run_data: Path
    """The project's run data; a plan on the machine lies directly in it."""

    @property
    def settings_place(self) -> str:
        """Where the settings are, for people."""
        return str(self.run_data / FILE_NAME)

    @property
    def spec_place(self) -> str:
        """Where the spec is, for people."""
        return str(self.run_data / CONTEXT_FILE)

    # The settings ---------------------------------------------------------------------

    def read_settings(self) -> bytes:
        return (self.run_data / FILE_NAME).read_bytes()

    def keep_settings(self) -> Callable[[], object]:
        """How to put the settings back as they are now."""
        path, before = self.run_data / FILE_NAME, self.read_settings()
        return lambda: path.write_bytes(before)

    # The spec -------------------------------------------------------------------------

    def read_spec(self) -> bytes:
        return (self.run_data / CONTEXT_FILE).read_bytes()

    def spec_text(self) -> str:
        """The spec, the starter included; UnicodeDecodeError when it isn't UTF-8."""
        return _universal(self.read_spec().decode("utf-8"))

    def write_spec(self, text: str) -> None:
        yaml_io.write_atomic(self.run_data / CONTEXT_FILE, text)

    # The tickets ----------------------------------------------------------------------

    def ticket_names(self) -> list[str]:
        """The names of the ticket files: ``*.md``, without hidden ones (``.T04-x.md.bak``).

        Sorted as strings: ``Path`` ordering ignores case on Windows, which would order the
        files differently there.
        """
        folder = self.run_data / TICKETS_DIR
        if not folder.is_dir():
            return []
        return sorted(
            path.name
            for path in folder.iterdir()
            if path.suffix == ".md" and not path.name.startswith(".") and path.is_file()
        )

    def read_ticket(self, name: str) -> bytes:
        return (self.run_data / TICKETS_DIR / name).read_bytes()


def plan_in(run_data: Path) -> Plan:
    """The plan of the project whose run data is in ``run_data``."""
    return Plan(run_data)


def open_plan(name: str, *, projects_dir: Path) -> Plan:
    """The plan of the project ``name``; ProjectError for a name that is none."""
    return plan_in(run_data_dir(name, projects_dir))


def has_spec(name: str, *, projects_dir: Path) -> bool:
    """``CONTEXT.md`` holds a spec: it isn't blank, and isn't the starter ``init`` wrote."""
    return spec_text(name, projects_dir=projects_dir) is not None


def spec_text(name: str, *, projects_dir: Path) -> str | None:
    """The project's spec, whole; None when ``has_spec`` is false."""
    try:
        data = open_plan(name, projects_dir=projects_dir).read_spec()
    except OSError:
        return None
    text = _universal(data.decode("utf-8", "replace"))
    return None if text.strip() in ("", CONTEXT_TEMPLATE.format(name=name).strip()) else text

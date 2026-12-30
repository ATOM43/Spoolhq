"""A project's plan: its settings, the spec and the tickets, wherever they live.

It lives in the run data on this machine, or with ``plan: repository`` in ``.spoolhq/`` of
the repository's default branch, where it can only be read (``committed.py``).

``Plan`` hands out the files' bytes and says where they are. Only ``services/tickets`` turns
tickets into objects, and only this package turns ``project.yaml`` into settings.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path

from spoolhq.services.projects import yaml_io
from spoolhq.services.projects.committed import CommittedPlan, read_committed
from spoolhq.services.projects.errors import FILE_NAME, PLAN_DIR, PlanReadOnly, ProjectError
from spoolhq.services.projects.folders import CONTEXT_FILE, TICKETS_DIR, run_data_dir
from spoolhq.services.projects.model import REPO_PLAN_OFF, repo_plan_allowed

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
class RepoPlace:
    """What the workspace's ``project.yaml`` says about a plan in the repository."""

    repo: Path | None
    """None when the file names no folder; loading the project says what is wrong."""
    branch: str


@dataclass(frozen=True)
class Plan:
    """The plan of one project. Reading a file raises OSError when it can't be read, and
    ProjectError when it is in the repository and can't be read there. One ``Plan`` reads one
    commit, so its files belong together; ask for a new one to see a newer commit."""

    run_data: Path
    """The project's run data; a plan on the machine lies directly in it."""
    place: RepoPlace | None = None
    """None: the plan is on the machine."""

    @property
    def in_repository(self) -> bool:
        return self.place is not None

    @cached_property
    def committed(self) -> CommittedPlan | None:
        """The plan in the repository; None when it is on the machine."""
        if self.place is None:
            return None
        if not repo_plan_allowed():
            raise ProjectError(REPO_PLAN_OFF)
        if self.place.repo is None:
            raise ProjectError(f"{FILE_NAME}: repo: names no folder to read the plan from")
        return read_committed(self.place.repo, self.place.branch)

    def check_writable(self) -> None:
        """PlanReadOnly for a plan in the repository. Call it before anything is written."""
        if self.in_repository:
            raise PlanReadOnly

    @property
    def settings_place(self) -> str:
        """Where the settings are, for people."""
        return str(self.run_data / FILE_NAME)

    def place_of(self, problem: str) -> str:
        """The file that a line of an error is about, for people."""
        name = problem.partition(": ")[0]
        if self.place is not None and self.place.repo is not None:
            if name.startswith(f"{PLAN_DIR}/"):
                return str(self.place.repo / name)
        return self.settings_place

    @property
    def spec_place(self) -> str:
        """Where the spec is, for people."""
        folder = self.run_data
        if self.place is not None and self.place.repo is not None:
            folder = self.place.repo / PLAN_DIR
        return str(folder / CONTEXT_FILE)

    # The settings ---------------------------------------------------------------------

    def read_settings(self) -> bytes:
        """The settings as they are written down; of two files, both."""
        local = (self.run_data / FILE_NAME).read_bytes()
        if self.committed is None:
            return local
        return local + b"\0" + (self.committed.read(FILE_NAME) or b"")

    def keep_settings(self) -> Callable[[], object]:
        """How to put the settings on this machine back as they are now."""
        path = self.run_data / FILE_NAME
        before = path.read_bytes()
        return lambda: path.write_bytes(before)

    # The spec -------------------------------------------------------------------------

    def read_spec(self) -> bytes:
        if self.committed is not None:
            return self.committed.read(CONTEXT_FILE) or b""
        return (self.run_data / CONTEXT_FILE).read_bytes()

    def spec_text(self) -> str:
        """The spec, the starter included; UnicodeDecodeError when it isn't UTF-8."""
        return _universal(self.read_spec().decode("utf-8"))

    def write_spec(self, text: str) -> None:
        self.check_writable()
        yaml_io.write_atomic(self.run_data / CONTEXT_FILE, text)

    # The tickets ----------------------------------------------------------------------

    def ticket_names(self) -> list[str]:
        """The names of the ticket files in the workspace: ``*.md``, without hidden ones
        (``.T04-x.md.bak``). With the plan in the repository these are the drafts, and
        ``committed`` has the approved ones.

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
    try:
        text = (run_data / FILE_NAME).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):  # loading the project says so
        return Plan(run_data)
    return Plan(run_data, _place(text))


@lru_cache(maxsize=64)
def _place(text: str) -> RepoPlace | None:
    try:
        data = yaml_io.parse(text)
    except ProjectError:
        return None
    if not isinstance(data, Mapping) or data.get("plan") != "repository":
        return None
    return RepoPlace(repo_folder(data), str(data.get("default_branch", "main")))


def repo_folder(data: object) -> Path | None:
    """The folder that settings, valid or not, name as ``repo``; None if they don't."""
    repo = data.get("repo") if isinstance(data, Mapping) else None
    try:
        path = Path(repo).expanduser() if isinstance(repo, str) and "\0" not in repo else None
    except RuntimeError:  # no such user in ~user
        return None
    return path if path is not None and path.is_absolute() else None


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
    except (OSError, ProjectError):
        return None
    text = _universal(data.decode("utf-8", "replace"))
    return None if text.strip() in ("", CONTEXT_TEMPLATE.format(name=name).strip()) else text

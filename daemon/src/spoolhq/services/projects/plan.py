"""A project's plan: its settings, the spec and the tickets, wherever they live.

It lives in the run data on this machine, or with ``plan: repository`` in ``.spoolhq/`` of
the repository's default branch: ``committed.py`` reads it, ``change.py`` changes it. Until
the first approval commits it, the spec is a draft in the run data then.

``Plan`` hands out the files' bytes and says where they are. Only ``services/tickets`` turns
tickets into objects, and only this package turns ``project.yaml`` into settings.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path

from spoolhq.services.projects import yaml_io
from spoolhq.services.projects.committed import CommittedPlan, read_committed
from spoolhq.services.projects.description import read_mark
from spoolhq.services.projects.errors import (
    FILE_NAME,
    PLAN_DIR,
    PlanMoved,
    ProjectError,
    SpecNotConfirmed,
)
from spoolhq.services.projects.folders import (
    BRIEF_DIRS,
    CONTEXT_FILE,
    TICKETS_DIR,
    run_data_dir,
)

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


def same_text(one: bytes | None, other: bytes | None) -> bool:
    """Equal but for line endings, which git may change in a commit."""
    if one is None or other is None:
        return one is other
    return one.replace(b"\r\n", b"\n") == other.replace(b"\r\n", b"\n")


def is_starter(text: str, name: str) -> bool:
    """Blank, or what ``init`` wrote."""
    text = _universal(text).strip()
    return text in ("", CONTEXT_TEMPLATE.format(name=name).strip())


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
        if self.place.repo is None:
            raise ProjectError(f"{FILE_NAME}: repo: names no folder to read the plan from")
        found = read_committed(self.place.repo, self.place.branch)
        if not (found.files or found.refused):
            raise PlanMoved(self.run_data.name)
        return found

    def at(self, committed: CommittedPlan) -> "Plan":
        """This plan as ``committed`` has it."""
        plan = Plan(self.run_data, self.place)
        plan.__dict__["committed"] = committed  # where cached_property keeps it
        return plan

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
        if self.place is not None and self.place.repo is not None and not self.spec_is_draft:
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

    @property
    def spec_is_draft(self) -> bool:
        """The plan is in the repository and has no spec there yet."""
        try:
            return self.committed is not None and self.committed.read(CONTEXT_FILE) is None
        except ProjectError:
            return False

    def read_spec(self) -> bytes:
        if self.committed is not None:
            spec = self.committed.read(CONTEXT_FILE)
            return self._drafted_spec() if spec is None else spec
        return (self.run_data / CONTEXT_FILE).read_bytes()

    def _drafted_spec(self) -> bytes:
        try:
            return (self.run_data / CONTEXT_FILE).read_bytes()
        except FileNotFoundError:
            return b""

    @property
    def spec_unconfirmed(self) -> bool:
        """The spec was drafted from the code and waits for the user (T141). One that is in the
        repository was confirmed by whoever committed it."""
        mark = read_mark(self.run_data)
        waits = mark is not None and not mark.confirmed
        return waits and (not self.in_repository or self.spec_is_draft)

    @property
    def spec_described(self) -> bool:
        """The spec was drafted from the code, confirmed or not: it says what exists."""
        if (mark := read_mark(self.run_data)) is None:
            return False
        if mark.confirmed or self.spec_unconfirmed:
            return True
        # Committed, and SpoolHQ stopped before it could mark that. Else it is someone else's.
        return same_text(self._drafted_spec(), self.read_spec())

    def spec_to_approve(self, name: str) -> dict[str, bytes]:
        """The drafted spec as a file of ``change_plan``; empty without one, and while it waits
        for the user."""
        data = self._drafted_spec() if self.spec_is_draft and not self.spec_unconfirmed else b""
        return {} if is_starter(data.decode("utf-8", "replace"), name) else {CONTEXT_FILE: data}

    def drop_spec_draft(self) -> None:
        """Remove the draft that is in the repository by now. Another one stays."""
        spec = self.committed.read(CONTEXT_FILE) if self.committed is not None else None
        if spec is not None and same_text(self._drafted_spec(), spec):
            (self.run_data / CONTEXT_FILE).unlink(missing_ok=True)

    def spec_text(self) -> str:
        """The spec for an agent, the starter included; SpecNotConfirmed while it waits for the
        user, UnicodeDecodeError when it isn't UTF-8."""
        if self.spec_unconfirmed:
            raise SpecNotConfirmed
        return _universal(self.read_spec().decode("utf-8"))

    def write_spec(self, text: str) -> None:
        """Write the spec on this machine (``workspace.save_spec`` says where it goes)."""
        yaml_io.write_atomic(self.run_data / CONTEXT_FILE, text)

    # The tickets ----------------------------------------------------------------------

    def ticket_names(self) -> list[str]:
        """The names of the ticket files in the workspace: ``*.md``, without hidden ones
        (``.T04-x.md.bak``). With the plan in the repository these are the drafts, and
        ``committed`` has the approved ones.

        Sorted as strings: ``Path`` ordering ignores case on Windows, which would order the
        files differently there.
        """
        return self._names(TICKETS_DIR)

    def _names(self, in_folder: str) -> list[str]:
        folder = self.run_data / in_folder
        if not folder.is_dir():
            return []
        return sorted(
            path.name
            for path in folder.iterdir()
            if path.suffix == ".md" and not path.name.startswith(".") and path.is_file()
        )

    def read_ticket(self, name: str) -> bytes:
        return (self.run_data / TICKETS_DIR / name).read_bytes()

    def brief_paths(self) -> list[str]:
        """The briefs in the workspace, like ``features/F01-x.md``, by the rules of
        ``ticket_names``."""
        return [f"{folder}/{name}" for folder in BRIEF_DIRS for name in self._names(folder)]

    def read_brief(self, path: str) -> bytes:
        return (self.run_data / path).read_bytes()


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
    """``CONTEXT.md`` holds a spec: it isn't blank, isn't the starter ``init`` wrote, and isn't a
    description that waits for the user."""
    return spec_text(name, projects_dir=projects_dir) is not None


def spec_text(name: str, *, projects_dir: Path) -> str | None:
    """The project's spec, whole; None when ``has_spec`` is false."""
    try:
        plan = open_plan(name, projects_dir=projects_dir)
        data = b"" if plan.spec_unconfirmed else plan.read_spec()
    except (OSError, ProjectError):
        return None
    text = _universal(data.decode("utf-8", "replace"))
    return None if is_starter(text, name) else text

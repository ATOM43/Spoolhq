"""The run loop's values: the context one run works in, how it ends, and its errors."""

import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

from spoolhq.core.daemon_lock import DaemonLock
from spoolhq.services.agents import AgentRunner
from spoolhq.services.audit import PARTS
from spoolhq.services.gates import DuePage, GateResult, GateRun, Sandbox
from spoolhq.services.git import CommitFiles, GitError, Worktree, WorktreeManager
from spoolhq.services.notes import NotesHome, notes_home
from spoolhq.services.projects import Agents as AgentSettings
from spoolhq.services.projects import NotConfirmed, Project, ProjectError
from spoolhq.services.runs import RUN_MODE, Attempt, EventKind, Run, RunLog, Usage, utc_now
from spoolhq.services.scheduler import SchedulerError
from spoolhq.services.tickets import Ticket, TicketError

if TYPE_CHECKING:
    from spoolhq.services.runloop.integrator import Integrator
    from spoolhq.services.runloop.unattended import Session


Mode = Literal["next", "ticket", "all", "queue"]
"""What a run works through: the next ready ticket, one ticket, every queued and then every
ready ticket, or only the tickets that wait to be unblocked (T130)."""


class GatesFn(Protocol):
    """``run_gates(worktree, commands, timeouts, log_dir)``; tests pass a fake.
    ``on_gate(name, done)`` is called as each gate starts, with the results so far;
    excerpts name their log relative to ``log_root``; ``smoke_enabled`` is
    ``gates.smoke.enabled``; the commands run in ``sandbox``;
    ``status`` lists a worktree's ``git status`` entries; the smoke command is asked to report
    on ``ui_pages``."""

    def __call__(
        self,
        worktree: Path,
        commands: Mapping[str, str],
        timeouts: Mapping[str, float],
        log_dir: Path,
        /,
        *,
        sandbox: Sandbox,
        on_gate: Callable[[str, tuple[GateResult, ...]], None] | None = None,
        log_root: Path | None = None,
        smoke_enabled: bool = True,
        status: Callable[[Path], Sequence[str]] | None = None,
        ui_pages: Sequence[DuePage] = (),
    ) -> GateRun: ...


class RunLoopError(Exception):
    """A request the run loop refuses: nothing to run, a run already active, a bad state.

    ``code`` names the refusal for API clients (``conflict`` unless a subclass says)."""

    code = "conflict"


@contextmanager
def user_errors() -> Iterator[None]:
    """Errors from the other services become RunLoopError, whose message is for the user."""
    try:
        yield
    except NotConfirmed as exc:
        raise NotConfirmedError(str(exc)) from exc
    except (ProjectError, TicketError, SchedulerError, GitError) as exc:
        raise RunLoopError(str(exc)) from exc


class NotFoundError(RunLoopError):
    """An unknown project, run or ticket."""

    code = "not_found"


class NotConfirmedError(RunLoopError):
    """The repository's commands wait for the user's confirmation; nothing runs before it."""

    code = "not_confirmed"


class RunActiveError(RunLoopError):
    """A run is already active in the project."""

    code = "run_locked"


class NotBlockedError(RunLoopError):
    """Unblock asked for a ticket that is not blocked."""

    code = "not_blocked"


class WorktreeGoneError(RunLoopError):
    """A kept run can't go on without its worktree; its ticket is blocked."""


class InputsNotReadyError(RunLoopError):
    """Files the ticket reads aren't committed; nothing was started for it."""


class CannotUnblockError(NotBlockedError):
    """Several tickets were to be unblocked and some can't be; nothing changed."""

    def __init__(self, problems: Mapping[str, str]) -> None:
        self.problems = dict(problems)
        """Why, by ticket id."""
        super().__init__("nothing was unblocked: " + "; ".join(self.problems.values()))


@dataclass(frozen=True)
class Agents:
    """The runner for each role. The daemon builds them per project from ``project.yaml``
    (``for_project``); tests may pass fixed ``FakeRunner``s instead."""

    implementer: AgentRunner
    reviewer: AgentRunner
    planner: AgentRunner | None = None
    """The planner's runner; ``None`` uses the implementer's."""

    @classmethod
    def for_project(cls, settings: AgentSettings) -> "Agents":
        """Each role's backend from ``agents.*``, with ``agents.backends``' endpoint."""
        return cls(
            implementer=settings.runner_for("implementer"),
            reviewer=settings.runner_for("reviewer"),
            planner=settings.runner_for("planner"),
        )


class EndKind(StrEnum):
    DONE = "done"
    """Approved and merged."""
    HELD = "awaiting_approval"
    """Approved and held for integration (the default until T14)."""
    BLOCKED = "blocked"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    STOPPED = "stopped"
    """The daemon is shutting down; startup recovery marks the run interrupted."""


@dataclass(frozen=True)
class Ending:
    kind: EndKind
    reason: str | None = None
    reset_at: datetime | None = None


@dataclass
class Flags:
    """Requests from other threads, checked by the worker between steps."""

    cancel: threading.Event = field(default_factory=threading.Event)
    """Also passed to the agent, so a cancel stops it at once."""
    pause: threading.Event = field(default_factory=threading.Event)
    stop: threading.Event = field(default_factory=threading.Event)


@lru_cache(maxsize=256)
def _notes_home_at(worktree: Path, base_sha: str) -> NotesHome:
    """A commit never changes, and one attempt asks a dozen times, at six git calls each."""
    return notes_home(CommitFiles(worktree, base_sha))


NOTE_MAX = 20_000
"""Characters of a user's note, which an event (``MAX_PAYLOAD_BYTES``) holds whatever they are."""


def usable_note(note: str) -> str:
    """The user's note for the next attempt, without the space around it; RunLoopError when it
    is blank or too long."""
    note = note.strip()
    if not note:
        raise RunLoopError("say what should change with --note")
    if len(note) > NOTE_MAX:
        raise RunLoopError(f"The note is too long: {NOTE_MAX:,} characters at most")
    return note


@dataclass
class RunPlace:
    """What there is of a run before its worktree."""

    project: Project
    workspace: Path
    projects_dir: Path
    run: Run
    run_log: RunLog

    def phase(self, name: str, text: str, attempt: Attempt | None = None) -> None:
        """Record a phase change (``run.phase``); ``text`` is the line the CLI prints."""
        record_phase(self.run_log, self.run.id, name, text, attempt)


@dataclass
class RunContext(RunPlace):
    """Everything one run works with. ``run`` and ``ticket`` are refreshed as they change."""

    home: Path
    ticket: Ticket
    worktrees: WorktreeManager
    worktree: Worktree
    agents: Agents
    integrator: "Integrator"
    gates: GatesFn
    sandbox: Sandbox
    """What every project command of the run runs in (``runloop/sandbox.py``)."""
    flags: Flags
    code_map: tuple[str | None, str | None] | None = None
    """``(HEAD it was built at or None if the worktree was dirty, the map or None)``,
    set by ``prompting.code_map``; None until the first attempt."""
    coverage_report: str | None = None
    """The coverage report the last gate run wrote and read a total from, set by
    ``quality.run_gates``; None when it can't be shown to be that run's."""
    ceiling: Callable[[], str | None] | None = None
    """An unattended run's spend check (``Session.watch``): why to pause now, or None."""
    clock: Callable[[], datetime] = utc_now
    not_installed: str | None = None
    """Set by ``preinstall`` when the attempt goes on without the packages: why install failed,
    for the prompt. Empty for a new stack's setup ticket that had nothing to install yet."""

    @property
    def ticket_id(self) -> str:
        return self.ticket.id

    @property
    def notes_home(self) -> NotesHome:
        """Where SpoolHQ's notes are, from the worktree's base commit: main's, never what
        the ticket's branch says."""
        return _notes_home_at(self.worktree.path, self.worktree.base_sha)

    def step(self, name: str, state: str, attempt: Attempt | None = None) -> None:
        """Record a ``step`` event; without ``attempt``, the run's latest one."""
        if attempt is None:
            attempt = self.run_log.list_attempts(self.run.id)[-1]
        record_step(self.run_log, self.run.id, name, state, attempt)


@dataclass(frozen=True)
class Beginning:
    """A run whose context is still to be made, in the worker: a ticket that starts from the
    beginning. ``make`` raises RunLoopError when the ticket is held or blocked instead."""

    place: RunPlace
    make: Callable[[], RunContext]


Begin = RunContext | Beginning


@dataclass
class Active:
    """A project's active run: working (``thread`` set) or paused."""

    ticket_id: str
    run_id: int
    flags: Flags
    thread: threading.Thread | None = None
    lock: DaemonLock | None = None
    session: "Session | None" = None
    """Set for an unattended ``run all``; stored on its run (``Session.save``)."""
    mode: Mode = "ticket"
    waits: bool = False
    """Paused before ``ticket_id`` had an attempt: by a change that isn't confirmed (T139), or
    by an outage (T158)."""
    ending: bool = False
    """The worker found nothing more to run, so it takes no further ticket."""
    not_again: set[str] = field(default_factory=set)
    """The tickets that couldn't start; an unattended run goes on without them."""

    def goes_on(self) -> bool:
        """Whether it takes another ticket after this one."""
        return self.mode in ("all", "queue")


@dataclass(frozen=True)
class Merged:
    """The last ticket merged into the default branch: its squash commit and tag."""

    ticket_id: str
    commit: str
    tag: str


@dataclass(frozen=True)
class Current:
    """``runs/current``: the active run, or the project's latest one."""

    project: str
    active: bool
    working: bool
    run: Run | None
    attempts: int
    usage: Usage | None
    phases: tuple[tuple[int, str], ...]
    """``(event id, line)`` for each phase change of ``run``."""
    last_merged: Merged | None = None
    """The most recently finished integration in the project, if any."""
    mode: Mode | None = None
    """What ``run`` works through; None without a run, or for one from before T130."""


def record_phase(
    run_log: RunLog,
    run_id: int,
    name: str,
    text: str,
    attempt: Attempt | None = None,
    mode: Mode | None = None,
) -> None:
    """Append a ``run.phase`` event; ``text`` is the line ``spool run`` prints. ``mode``
    says what the run works through from here on."""
    run_log.append_event(
        run_id,
        EventKind.RUN_PHASE,
        {"phase": name, "text": text, **({RUN_MODE: mode} if mode else {})},
        attempt_id=attempt.id if attempt is not None else None,
    )


STEPS = ("worktree", "implement", "gates", "review", "policy", "integrate")
PLAN_STEPS = ("stack", "setup", "code_map", "ui_spec", "plan")
"""A plan run's steps, ``stack`` only in a project that has none; every
reader of ``step`` events ignores names it doesn't know."""
DESCRIBE_STEPS = ("graphify", "code_map", "read")
STEP_STATES = ("running", "passed", "failed", "skipped")


def record_step(
    run_log: RunLog,
    run_id: int,
    name: str,
    state: str,
    attempt: Attempt | None = None,
    extra: Mapping[str, Any] | None = None,
) -> None:
    """Append a ``step`` event; the worktree step comes before attempt 1. ``extra``
    adds fields (the gates step's ``gate`` and ``done``) or replaces them (in a plan run
    ``attempt`` counts the times a step's agent was asked)."""
    assert name in (*STEPS, *PLAN_STEPS, *DESCRIBE_STEPS, *PARTS) and state in STEP_STATES  # noqa: S101 - a programming error
    payload = {"step": name, "state": state, "attempt": attempt.number if attempt else 1}
    run_log.append_event(
        run_id,
        EventKind.STEP,
        {**payload, **(extra or {})},
        attempt_id=attempt.id if attempt is not None else None,
    )

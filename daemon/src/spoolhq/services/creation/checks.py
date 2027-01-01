"""Checking the stack commands on their own: each once, in a temporary detached worktree of
the last commit, never in the user's checkout. Opening existing code does it as its last step,
and ``CommandChecks`` later, for the app's **Check**. What failed is kept for the project
(``services/projects/commands_check.py``).
"""

import copy
import logging
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from spoolhq.services.creation.request import StackCommands, allowed_commands
from spoolhq.services.gates import GateName, GateResult, GateStatus, Unsandboxed, try_command
from spoolhq.services.git import GitError, remove_path, run_git
from spoolhq.services.projects import Commands, run_data_dir, settings_to_run
from spoolhq.services.projects.commands_check import OUTPUT_CHARS, FailedCheck, record_checks

logger = logging.getLogger(__name__)

TIMEOUTS_S: dict[GateName, float] = {"install": 600.0, "lint": 300.0, "test": 300.0}
CHECKS_WORKTREE = "T00"
"""The temporary worktree's folder under ``<worktrees>/<project>``: shaped like a ticket
id that is never assigned (numbers start at T01), so the T08 startup cleanup removes one
a crashed daemon left behind."""
GATE_MESSAGES = {
    GateStatus.FAILED: "The {gate} command failed",
    GateStatus.TIMED_OUT: "The {gate} command timed out",
    GateStatus.ERROR: "The {gate} command couldn't start",
}
NO_COPY = "Couldn't make a copy of your last commit"
CLOSE_WAIT_S = 15.0


def _remove_worktree(repo: Path, path: Path) -> None:
    run_git(["worktree", "remove", "--force", str(path)], repo)
    if path.exists() or path.is_symlink():
        remove_path(path)
    run_git(["worktree", "prune"], repo)


@contextmanager
def checks_worktree(repo: Path, path: Path, branch: str) -> Iterator[Path]:
    """A detached worktree of ``branch``'s last commit at ``path``, removed when the block
    ends, whatever happens (a leftover from a crash is removed first)."""
    _remove_worktree(repo, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ref = f"refs/heads/{branch}"
    run_git(["worktree", "add", "--detach", "--quiet", str(path), ref], repo).check()
    try:
        yield path
    finally:
        try:
            _remove_worktree(repo, path)
            if not any(path.parent.iterdir()):
                path.parent.rmdir()
        except (GitError, OSError):
            logger.warning("couldn't remove the checks worktree", extra={"path": str(path)})


def check_each(
    commands: Mapping[str, str],
    cwd: Path,
    cancel: threading.Event,
    timeouts: Mapping[GateName, float] = TIMEOUTS_S,
) -> Iterator[GateResult]:
    """Run each command in ``cwd`` and give its result. Nothing runs after an install that
    didn't pass; a command that ``cancel`` stopped has no result."""
    for name in TIMEOUTS_S:
        if name not in commands:
            continue
        result = try_command(
            name,
            commands[name],
            cwd,
            timeouts[name],
            cancel,
            sandbox=Unsandboxed("a command you gave, checked before any ticket"),
        )
        if cancel.is_set():
            return
        yield result
        if name == "install" and result.status is not GateStatus.PASSED:
            return


def _plain(output: str) -> str:
    """``output`` without control characters, for a terminal and for the app."""
    text = output.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or not (ord(c) < 32 or 127 <= ord(c) < 160))


@dataclass(frozen=True)
class Checked:
    gate: GateName
    command: str
    status: GateStatus
    output: str


def check_last_commit(
    name: str,
    repo: Path,
    branch: str,
    commands: Mapping[str, str],
    *,
    current: Commands,
    projects_dir: Path,
    worktrees_dir: Path,
    cancel: threading.Event,
    timeouts: Mapping[GateName, float] = TIMEOUTS_S,
) -> Iterator[Checked]:
    """Check ``commands`` on the last commit of ``branch`` and keep what failed for the project
    ``name``, whose commands are ``current``. GitError when there can be no copy."""
    path = worktrees_dir.expanduser() / name / CHECKS_WORKTREE
    with checks_worktree(repo, path, branch) as worktree:
        commit = run_git(["rev-parse", "HEAD"], worktree).check().stdout.strip()
        for result in check_each(commands, worktree, cancel, timeouts):
            gate: GateName = result.name
            done = Checked(gate, result.command, result.status, _plain(result.excerpt))
            fine = result.status is GateStatus.PASSED
            failed = {
                "gate": gate,
                "command": done.command,
                "status": done.status.value,
                "commit": commit,
                "time": datetime.now(UTC).isoformat(timespec="seconds"),
                "output": done.output[-OUTPUT_CHARS:],
            }
            record_checks(
                run_data_dir(name, projects_dir),
                passed=[(gate, done.command)] if fine else [],
                failed=[] if fine else [FailedCheck.model_validate(failed)],
                current=current,
            )
            yield done


class CheckRefused(Exception):
    """The commands can't be checked now; the message says why."""


@dataclass
class Check:
    commands: dict[str, str]
    """What is checked, in this order."""
    state: Literal["running", "done", "stopped", "failed"] = "running"
    """``failed``: they couldn't be checked at all, for ``message``."""
    results: list[Checked] = field(default_factory=list)
    message: str | None = None


class CommandChecks:
    """The daemon's checks, one at a time per project, each on a thread of its own because
    tests take longer than a request may. The latest one is kept in memory."""

    def __init__(
        self,
        *,
        projects_dir: Path,
        worktrees_dir: Path,
        blocked: Callable[[str], str | None] = lambda project: None,
    ) -> None:
        """``blocked`` says why nothing may be checked in a project now."""
        self._projects_dir, self._worktrees_dir = projects_dir, worktrees_dir
        self._blocked = blocked
        self._lock = threading.Lock()
        self._checks: dict[str, tuple[Check, threading.Event, threading.Thread]] = {}

    def start(self, project: str, commands: StackCommands | None = None) -> Check:
        """Check ``commands``, or the project's own. CreationError for one that isn't allowed,
        ProjectError while the project's commands aren't confirmed, CheckRefused otherwise."""
        settings = settings_to_run(project, projects_dir=self._projects_dir)
        own = StackCommands(**{gate: getattr(settings.commands, gate) for gate in TIMEOUTS_S})
        wanted = allowed_commands(commands or own)
        if not wanted:
            raise CheckRefused("There is no command to check")
        limits = settings.gates.timeouts
        timeouts: dict[GateName, float] = {g: getattr(limits, g) for g in TIMEOUTS_S}
        check, cancel = Check(wanted), threading.Event()

        def run() -> None:
            state: Literal["done", "stopped", "failed"] = "failed"
            message = None
            try:
                for result in check_last_commit(
                    project,
                    settings.repo_path,
                    settings.default_branch,
                    wanted,
                    current=settings.commands,
                    projects_dir=self._projects_dir,
                    worktrees_dir=self._worktrees_dir,
                    cancel=cancel,
                    timeouts=timeouts,
                ):
                    with self._lock:
                        check.results.append(result)
                state = "stopped" if cancel.is_set() else "done"
            except (GitError, OSError) as exc:
                message = f"{NO_COPY}: {exc}"
            except Exception:
                logger.exception("checking the commands failed", extra={"project": project})
                message = "Unexpected error"
            finally:
                with self._lock:
                    check.state, check.message = state, message

        thread = threading.Thread(target=run, name=f"check-{project}", daemon=True)
        with self._lock:
            before = self._checks.get(project)
            if before is not None and before[0].state == "running":
                raise CheckRefused("The commands are being checked already")
            self._checks[project] = (check, cancel, thread)
        # Only now: a deletion that began meanwhile either sees this check or is seen here.
        if why := self._blocked(project):
            with self._lock:
                del self._checks[project]
            raise CheckRefused(f"The commands can't be checked now: {why}")
        thread.start()
        return self._copy(check)

    def _copy(self, check: Check) -> Check:
        with self._lock:
            return copy.deepcopy(check)

    def get(self, project: str) -> Check | None:
        """The latest check since the daemon started, as it is now."""
        found = self._checks.get(project)
        return None if found is None else self._copy(found[0])

    def running(self, project: str) -> bool:
        found = self._checks.get(project)
        return found is not None and found[0].state == "running"

    def cancel(self, project: str) -> Check | None:
        """Stop the check and wait until its copy is removed."""
        if (found := self._checks.get(project)) is not None:
            found[1].set()
            if found[2].ident is not None:
                found[2].join(CLOSE_WAIT_S)
        return self.get(project)

    def forget(self, project: str) -> None:
        """The project was deleted."""
        self._checks.pop(project, None)

    def close(self) -> None:
        for project in list(self._checks):
            self.cancel(project)

"""Every call that a worker makes fails once, in turn, and nothing stays stuck (T175).

The functions are compiled again with each call going through a ``Trap``, so a call that is
added later is tested too. The agents, gates and merges are left out: ``drive_ticket`` only
says how its ticket ended.
"""

import ast
import inspect
import sqlite3
import sys
import textwrap
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from spoolhq.services.git import GitError, Worktree, WorktreeManager
from spoolhq.services.projects import ProjectError
from spoolhq.services.runloop import RunLoop, confirming, delivered, queue, unblock_several, worker
from spoolhq.services.runloop import inputs as inputs_module
from spoolhq.services.runloop import loop as loop_module
from spoolhq.services.runloop.model import Ending, EndKind, RunContext, RunLoopError
from spoolhq.services.runloop.outage import OutageError
from spoolhq.services.runs import RunStatus
from tests.services.runloop.conftest import LoopFactory, write_ticket
from tests.services.runloop.test_loop import lock_is_free
from tests.services.runloop.test_never_stuck import nothing_is_stuck
from tests.services.runloop.test_queue import NOTE, limits, log_of

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

IDS = ("T01", "T02", "T03")
NOT_TRAPPED = {"finishing.finish"}
"""The last word itself; its steps fail in turn in ``test_each_last_step_is_tried_alone``."""


CHECKS: dict[str, tuple[str, object]] = {
    "plan_behind": ("catch_up_plan", "main has moved"),
    "github_away": ("catch_up_plan", OutageError("github.com", "github", "no answer")),
    "merge_gone": ("merge_gone", "its merge isn't in main"),
    "worker_fails": ("merge_gone", RuntimeError("no such object")),
    "settings_broken": ("next_settings", ProjectError("project.yaml is invalid")),
    "not_confirmed": ("next_settings", None),
}
"""What a check before T02 says, by the scenario's name."""


@dataclass
class Trap:
    """Notes each call it is asked for, and does ``act`` before the one called ``at``."""

    reached: list[str] = field(default_factory=list)
    at: str | None = None
    act: Callable[[], None] | None = None

    def __call__(self, name: str, function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        self.reached.append(name)
        if name == self.at and self.act is not None:
            act, self.act = self.act, None
            act()
        return function(*args, **kwargs)


class _Through(ast.NodeTransformer):
    def __init__(self, function: str) -> None:
        self.function = function
        self.names: list[str] = []

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        called = ast.unparse(node.func)
        if called in NOT_TRAPPED:
            return node
        name = f"{self.function}:{node.lineno}:{node.col_offset} {called[:60]}"
        self.names.append(name)
        through = ast.Name("_trap", ast.Load())
        return ast.Call(through, [ast.Constant(name), node.func, *node.args], node.keywords)


def trapped(trap: Trap, module: ModuleType, name: str) -> tuple[Any, list[str]]:
    """``module.name`` with every call going through ``trap``, and the calls' names."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(module, name))))
    through = _Through(name)
    tree = ast.fix_missing_locations(through.visit(tree))
    found: dict[str, Any] = {}
    module.__dict__["_trap"] = trap
    exec(compile(tree, f"<trapped {name}>", "exec"), module.__dict__, found)  # noqa: S102
    return found[name], through.names


class Rig:
    """One project, whose tickets end as ``kinds`` says."""

    def __init__(self, loop: RunLoop, project: Path, patch: pytest.MonkeyPatch) -> None:
        self.loop, self.project, self.trap = loop, project, Trap()
        self.kinds: dict[str, EndKind | Exception] = {}
        self.begins: dict[str, Exception] = {}
        self.missing: set[str] = set()
        self.answers: dict[str, object] = {}
        """What the checks before the next ticket say, by their name."""
        self.calls: list[str] = []
        self.before = 0
        """The last run before the scenario."""
        patch.setattr(worker, "_trap", self.trap, raising=False)
        patch.setattr(inputs_module, "_trap", self.trap, raising=False)
        patch.setattr(worker, "drive_ticket", self.drive)
        real = inputs_module.not_ready
        patch.setattr(
            inputs_module,
            "not_ready",
            lambda s, t: "a file is missing" if t.id in self.missing else real(s, t),
        )
        create = WorktreeManager.create

        def begun(manager: WorktreeManager, ticket_id: str, title: str, run_id: int) -> Worktree:
            if ticket_id in self.begins:
                raise self.begins[ticket_id]
            return create(manager, ticket_id, title, run_id)

        patch.setattr(WorktreeManager, "create", begun)
        for module_, check in (
            (delivered, "catch_up_plan"),
            (delivered, "merge_gone"),
            (confirming, "next_settings"),
            (queue, "take"),
        ):
            patch.setattr(module_, check, self.answering(check, getattr(module_, check)))
        for module, name in (
            (worker, "work"),
            (worker, "_end"),
            (worker, "_following"),
            (inputs_module, "_start_over"),
        ):
            function, names = trapped(self.trap, module, name)
            patch.setattr(module, name, function)
            self.calls += names
            if name == "work":
                patch.setattr(loop_module, "work", function)

    def answering(self, check: str, real: Callable[..., Any]) -> Callable[..., Any]:
        def answer(*args: Any, **kwargs: Any) -> Any:
            if check not in self.answers or threading.current_thread().name == "MainThread":
                return real(*args, **kwargs)
            said = self.answers[check]
            if check == "take":  # which takes the ticket out of the queue first
                queue.leave_with_note(args[3], args[4])
            if isinstance(said, Exception):
                raise said
            return said

        return answer

    def drive(self, ctx: RunContext, _kind: object) -> Ending:
        if ctx.flags.stop.is_set():
            return Ending(EndKind.STOPPED)
        if ctx.flags.cancel.is_set():
            return Ending(EndKind.CANCELLED, "cancelled by the user")
        kind = self.kinds.get(ctx.ticket_id, EndKind.DONE)
        if isinstance(kind, Exception):
            raise kind
        return Ending(kind, f"{kind.value} here")

    def go(self, scenario: str) -> None:
        """Play ``scenario`` from the beginning; what it raises to the user is let through."""
        self.kinds, self.begins, self.missing, self.answers = {}, {}, set(), {}
        loop = self.loop
        self.before = max((run.id for run in log_of(loop).list_runs(limit=1)), default=0)
        match scenario:
            case "plan":
                loop.start("demo", "all")
            case "drive_fails":
                self.kinds = {"T01": RuntimeError("the gates broke")}
                loop.start("demo", "all")
            case "queue" | "queue_refused":
                self.kinds = {"T01": EndKind.BLOCKED, "T02": EndKind.BLOCKED}
                for ticket_id in ("T01", "T02"):
                    loop.start("demo", ticket_id=ticket_id)
                    loop.wait("demo", 30)
                self.kinds = {}
                if scenario == "queue_refused":
                    self.answers = {"take": RunLoopError("not now")}
                unblock_several(loop, "demo", ["T01", "T02"], NOTE)
            case "files_missing":
                self.missing = {"T02"}
                loop.start("demo", "all")
            case "start_over":
                self.missing = {"T01"}
                with pytest.raises(RunLoopError):
                    loop.start("demo", ticket_id="T01")
                self.missing = set()
                loop.unblock("demo", "T01", NOTE)
            case "cannot_begin" | "agent_away" | "begin_broken":
                raised = {
                    "cannot_begin": GitError("no space left"),
                    "agent_away": OutageError("api.example", "agent", "no answer"),
                    "begin_broken": RuntimeError("no start"),
                }
                self.begins = {"T02": raised[scenario]}
                loop.start("demo", "all")
            case _ if scenario in CHECKS:
                check, said = CHECKS[scenario]
                self.answers = {check: said}
                loop.start("demo", "all")
            case kind:
                self.kinds = {"T01": EndKind(kind)}
                loop.start("demo", "all")
        loop.wait("demo", 30)

    def tidy(self) -> None:
        """What a restart and a user do: recover, cancel the paused run, remove the kept work."""
        self.trap.at = self.trap.act = None
        loop, log = self.loop, log_of(self.loop)
        for run in log.list_runs(limit=1000):
            if run.status is RunStatus.RUNNING:
                log.set_run_status(run.id, RunStatus.INTERRUPTED)
        if loop.active("demo"):
            loop.cancel("demo")
        manager = loop._manager(loop._project("demo")[0])
        for info in manager.list_worktrees():
            manager.teardown(info.ticket_id)
        for ticket_id in IDS:
            write_ticket(self.project, ticket_id)


SCENARIOS = (
    "plan",
    *CHECKS,
    "queue_refused",
    "drive_fails",
    "queue",
    "files_missing",
    "start_over",
    "cannot_begin",
    "agent_away",
    "begin_broken",
    "awaiting_approval",
    "blocked",
    "paused",
    "cancelled",
)
ERRORS: dict[str, Callable[[], Exception]] = {
    "os": lambda: OSError("no space left on device"),
    "git": lambda: GitError("index.lock exists"),
    "sqlite": lambda: sqlite3.OperationalError("database is locked"),
    "plain": lambda: Exception("boom"),
}
WHOLE = sys.platform == "linux"
"""The other systems run one error and one request: the code is the same, git is slow there."""


@pytest.fixture(params=[False, True], ids=["attended", "unattended"])
def rig(
    request: pytest.FixtureRequest,
    make_loop: LoopFactory,
    project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Rig:
    limits(projects_dir, unattended=request.param)
    return Rig(make_loop([])[0], project, monkeypatch)


def where_reached(rig: Rig) -> dict[str, str]:
    """Each call and the first scenario that reaches it."""
    found: dict[str, str] = {}
    for scenario in SCENARIOS:
        rig.trap.reached.clear()
        rig.go(scenario)
        nothing_is_stuck(rig.loop, rig.project, rig.before)
        for name in rig.trap.reached:
            found.setdefault(name, scenario)
        rig.tidy()
    return found


# The call that logs the worker's own failure fails as well.
@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("error", ERRORS if WHOLE else ["os"])
def test_nothing_is_stuck_whichever_call_fails(rig: Rig, error: str) -> None:
    def fail() -> None:
        raise ERRORS[error]()

    found = where_reached(rig)
    for name, scenario in found.items():
        rig.trap.at, rig.trap.act = name, fail
        try:
            rig.go(scenario)
        except Exception as exc:  # noqa: BLE001 - told to the user, who asked for it
            assert str(exc) == str(ERRORS[error]()), name
        assert rig.trap.act is None, f"{name} wasn't reached"
        try:
            nothing_is_stuck(rig.loop, rig.project, rig.before)
        except AssertionError as exc:
            raise AssertionError(f"{error} at {name} in {scenario}: {exc}") from exc
        rig.tidy()  # the next round's start shows that a new run can be started


@pytest.mark.parametrize("rig", [True], ids=["unattended"], indirect=True)
def test_the_scenarios_reach_every_call(rig: Rig) -> None:
    assert sorted(set(rig.calls) - set(where_reached(rig))) == []


@pytest.mark.parametrize("asked", ["cancel", "stop"] if WHOLE else ["cancel"])
def test_a_cancel_or_a_stop_at_any_moment_breaks_nothing(rig: Rig, asked: str) -> None:
    def ask() -> None:
        if (active := rig.loop._active.get("demo")) is not None:
            getattr(active.flags, asked).set()

    found = where_reached(rig)
    for name, scenario in found.items():
        rig.trap.at, rig.trap.act = name, ask
        rig.go(scenario)
        for run in log_of(rig.loop).list_runs(limit=1000):
            if run.id > rig.before:
                assert "SpoolHQ couldn't" not in str(run.reason), f"{asked} at {name}"
        if asked == "cancel":
            nothing_is_stuck(rig.loop, rig.project, rig.before)
        else:
            assert lock_is_free(rig.project), name
        rig.tidy()

"""A job that can't start, or whose end can't be recorded, leaves no run ``running`` (T175)."""

import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.devtools.fake_runner import SCENARIOS_DIR, fill_drafts
from spoolhq.services.agents import FakeRunner
from spoolhq.services.creation import CommandChecks
from spoolhq.services.runloop import RunLoopError, describing, drafting, planning
from spoolhq.services.runs import AttemptStatus, RunLog, RunStatus
from tests.conftest import DASHBOARD_PLAN
from tests.services.runloop import test_auditing
from tests.services.runloop.test_describing import World, world

__all__ = ["world"]
pytestmark = pytest.mark.integration


JOB_THREADS = ("plan-", "draft-", "describe-", "audit-", "check-")


def no_thread(patch: pytest.MonkeyPatch) -> None:
    """Refuse the job's own thread. On Windows ``subprocess`` needs threads to read output."""
    start = threading.Thread.start

    def refuse(thread: threading.Thread) -> None:
        if thread.name.startswith(JOB_THREADS):
            raise RuntimeError("can't start new thread")
        start(thread)

    patch.setattr(threading.Thread, "start", refuse)


@pytest.fixture(params=["here", "windows"])
def reading(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A program's output is read as on this system, and with a thread's help as on Windows."""
    if request.param == "here":
        return
    real: Callable[..., Any] = vars(subprocess.Popen)["_communicate"]

    def communicate(*args: Any, **kwargs: Any) -> Any:
        thread = threading.Thread(target=lambda: None)
        thread.start()
        thread.join()
        return real(*args, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "_communicate", communicate)


def closed(log: RunLog, reason: str) -> None:
    [run] = log.list_runs(limit=1)
    assert run.status is RunStatus.BLOCKED and reason in str(run.reason)
    [attempt] = log.list_attempts(run.id)
    assert attempt.status is AttemptStatus.ERROR


def starts(world: World) -> dict[str, tuple[Callable[[], object], Callable[[], object]]]:
    """How each job starts, and how to wait for it."""
    jobs = world.jobs()
    world.plans.runner = FakeRunner(DASHBOARD_PLAN)
    world.drafts.runner = FakeRunner(SCENARIOS_DIR / "plan.jsonl", render=fill_drafts)
    found: list[str] = []

    def draft() -> None:
        found.append(world.drafts.start("demo", "add an export").id)

    return {
        "plan": (lambda: world.plans.start("demo"), lambda: world.plans.wait("demo", 30)),
        "draft": (draft, lambda: world.drafts.wait("demo", found[-1], 30)),
        "describe": (lambda: jobs.start("demo"), lambda: jobs.wait("demo", 30)),
    }


@pytest.mark.usefixtures("reading")
@pytest.mark.parametrize("job", ["plan", "draft", "describe"])
def test_a_job_without_a_thread_can_be_started_again(
    world: World, monkeypatch: pytest.MonkeyPatch, job: str
) -> None:
    start, wait = starts(world)[job]
    with monkeypatch.context() as patch:
        no_thread(patch)
        with pytest.raises(RuntimeError, match="new thread"):
            start()
    log = world.registry.get("demo").run_log
    closed(log, "internal error: can't start new thread")
    world.plans.close()  # joins no thread that never ran
    world.drafts.close()
    start()
    wait()
    assert log.list_runs(limit=1)[0].status is not RunStatus.RUNNING


@pytest.mark.parametrize("job", ["plan", "draft", "describe"])
def test_an_end_that_cannot_be_recorded_closes_the_run(
    world: World, monkeypatch: pytest.MonkeyPatch, job: str
) -> None:
    def fail(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(planning, "record_end", fail)
    monkeypatch.setattr(drafting.DraftJobs, "_record", staticmethod(fail))
    monkeypatch.setattr(describing.DescribeJobs, "_record", staticmethod(fail))
    start, wait = starts(world)[job]
    start()
    wait()
    closed(world.registry.get("demo").run_log, "the end couldn't be recorded: disk full")


@pytest.mark.usefixtures("reading")
def test_an_audit_does_the_same(
    run_project: Path,
    git_repo: Path,
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = test_auditing.World(run_project, git_repo, home, tmp_path)
    try:
        with monkeypatch.context() as patch:
            no_thread(patch)
            with pytest.raises(RuntimeError, match="new thread"):
                world.jobs.start("demo", measure_only=True)
        log = world.registry.get("demo").run_log
        closed(log, "can't start new thread")

        def fail(*_args: object) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(type(world.jobs), "_record", staticmethod(fail))
        world.jobs.start("demo", measure_only=True)
        world.jobs.wait("demo", 60)
        closed(log, "the end couldn't be recorded (OSError)")
    finally:
        world.jobs.close()
        world.registry.close()


@pytest.mark.parametrize("broken", ["thread", "blocked"])
def test_a_check_that_cannot_start_is_forgotten(
    run_project: Path, home: Path, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    def blocked(_project: str) -> str | None:
        if broken == "blocked":
            raise RunLoopError("can't start new thread: unreadable")
        return None

    checks = CommandChecks(
        projects_dir=run_project.parent, worktrees_dir=home / "worktrees", blocked=blocked
    )
    with monkeypatch.context() as patch:
        no_thread(patch)
        with pytest.raises((RuntimeError, RunLoopError), match="can't start new thread"):
            checks.start("demo")
    assert not checks.running("demo")

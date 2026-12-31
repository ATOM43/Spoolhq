"""A ticket that was blocked before the plan moved goes on after it (T159)."""

import shlex
import sys
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import run_gates
from spoolhq.services.git import hides_plan
from spoolhq.services.moving import move_plan
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.projects.open_move import Place
from spoolhq.services.runloop import LocalIntegrator
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.conftest import commit_file, fake_tool_cmd, run_git
from tests.repo_plan import confirm_now
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_notes_files import outcome, run
from tests.services.runloop.test_plan_not_in_worktree import TOOL, disk
from tests.services.runloop.test_smoke_gate import set_commands
from tests.services.runloop.test_unattended import status

__all__ = ["disk"]  # a fixture

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("to", ["repository", "machine"])
@pytest.mark.parametrize("own_sparse", [False, True])
def test_a_ticket_that_was_blocked_before_the_move_is_finished_after_it(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    projects_dir: Path,
    worktrees: Path,
    tmp_path: Path,
    disk: list[Any],
    to: Place,
    own_sparse: bool,
) -> None:
    look, wait, flag = tmp_path / "tool.py", tmp_path / "wait.py", tmp_path / "flag"
    look.write_text(TOOL, encoding="utf-8", newline="\n")
    text = f"import pathlib, sys\nsys.exit(0 if pathlib.Path({str(flag)!r}).exists() else 'no')\n"
    wait.write_text(text, encoding="utf-8", newline="\n")
    python = Path(sys.executable).as_posix()
    # With the repository's own sparse checkout SpoolHQ doesn't hide the plan.
    checked = {} if own_sparse else {"format_check": shlex.join([python, look.as_posix(), "look"])}
    set_commands(
        projects_dir,
        lint=fake_tool_cmd("pass"),
        test=shlex.join([python, wait.as_posix()]),
        **checked,
    )
    settings = load_project("demo", projects_dir=projects_dir)
    settings.limits.gate_retries = 0
    save_project(settings, projects_dir=projects_dir)
    if own_sparse:
        run_git(repo, "config", "core.sparseCheckout", "true")
    log = registry.get("demo").run_log

    def move(place: Place) -> None:
        move_plan("demo", place, projects_dir=projects_dir, run_log=log)

    if to == "machine":
        move("repository")
        confirm_now(projects_dir)
    agent = FakeRunner([transcripts.implement(), transcripts.implement({"b.py": "y = 1\n"})])
    loop, _ = make_loop(
        agent, [transcripts.review("approve")] * 2, integrator=LocalIntegrator(clock=clock)
    )
    loop.gates = run_gates
    run(loop)
    assert outcome(registry)[0] is RunStatus.BLOCKED
    worktree = worktrees / "demo" / "T01"

    move(to)
    assert status(projects_dir, "T01") == "blocked"
    commit_file(repo, "other.py", "z = 1\n", "main moves on")
    flag.touch()
    disk.clear()
    loop.unblock("demo", "T01", "It works now.")
    loop.wait("demo")
    assert outcome(registry)[0] is RunStatus.DONE, outcome(registry)
    assert status(projects_dir, "T01") == "done"
    assert bool(disk) == (own_sparse and to == "repository") and not worktree.exists()
    changed = run_git(repo, "show", "--name-only", "--format=", "main").split()
    assert not [name for name in changed if name.startswith(".spoolhq/")]
    there = run_git(repo, "ls-tree", "--name-only", "main").split()
    assert (".spoolhq" in there) == (to == "repository") and not hides_plan(repo)

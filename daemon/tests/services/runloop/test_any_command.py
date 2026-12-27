"""What an agent does with its own commands reaches git only through SpoolHQ (T132): a
deleted and a moved file are committed as such, and what may not go is still caught."""

from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.runloop import IntegrationResult, LocalIntegrator, RunContext
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.conftest import commit_file, run_git
from tests.services.runloop.conftest import (
    Hooked,
    LoopFactory,
    ManualClock,
    Transcripts,
)
from tests.services.runloop.test_notes_files import outcome
from tests.services.runloop.test_repo_safety import run_once

pytestmark = pytest.mark.integration

NOTES = "docs/spoolhq/PROGRESS.md"
LONG = "".join(f"line {number}\n" for number in range(20))


@pytest.fixture
def files(repo: Path, project: Path) -> None:
    for name in ("old.py", "util.py"):
        commit_file(repo, name, f"# {name}\n{LONG}", name)
    (repo / "tests" / "acceptance").mkdir(parents=True)
    (repo / NOTES).parent.mkdir(parents=True)
    commit_file(repo, "tests/test_old.py", "def test_old():\n    assert True\n", "a test")
    commit_file(repo, NOTES, "# Progress\n", "notes")
    command = "{argv: [just, x], exit_code: 0, stdout: x}"
    cases = f"ticket: T01\ncases:\n- name: cli\n  item: 1\n  command: {command}\n"
    commit_file(repo, "tests/acceptance/T01.yaml", cases, "cases")


def acting(act: Callable[[Path], None], transcripts: Transcripts) -> Hooked:
    """An implementer that also does ``act``, as its shell could."""
    done: list[bool] = []

    def before(policy: AgentPolicy) -> None:
        if not done:
            done.append(True)
            act(policy.worktree)

    return Hooked(FakeRunner([transcripts.implement()] * 2), before)


def test_a_deleted_and_a_moved_file_are_committed_as_such(
    files: None,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    clock: ManualClock,
) -> None:
    def act(worktree: Path) -> None:
        (worktree / "old.py").unlink()
        (worktree / "lib").mkdir()
        (worktree / "util.py").rename(worktree / "lib" / "util.py")

    seen: list[str] = []

    class Looking(LocalIntegrator):
        def integrate(self, ctx: RunContext) -> IntegrationResult:
            seen.extend(
                run_git(
                    ctx.worktree.path, "show", "--name-status", "-M", "--format=", "HEAD"
                ).splitlines()
            )
            return super().integrate(ctx)

    loop, _ = make_loop(
        acting(act, transcripts), [transcripts.review("approve")], integrator=Looking(clock=clock)
    )
    run_once(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    assert seen == ["A\thello.py", "R100\tutil.py\tlib/util.py", "D\told.py"]
    tracked = run_git(repo, "ls-tree", "-r", "--name-only", "main").split()
    assert "lib/util.py" in tracked and not {"old.py", "util.py"} & set(tracked)


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("tests/test_old.py", "tests/test_old.py"),
        (NOTES, f"The agent edited notes files: {NOTES}"),
        ("tests/acceptance/T01.yaml", "The agent changed its acceptance cases"),
    ],
)
def test_what_may_not_be_deleted_is_still_caught(
    files: None,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    name: str,
    said: str,
) -> None:
    agent = acting(lambda worktree: (worktree / name).unlink(), transcripts)
    loop, _ = make_loop(agent, [transcripts.review("approve")] * 2)
    run_once(loop)
    status, reason, attempts = outcome(registry)
    assert attempts[0][1] != "approved"
    prompts = [call[0] for call in agent.inner.calls]  # type: ignore[attr-defined]
    assert said in "".join(prompts[1:]) + (reason or ""), (status, reason, attempts)
    assert name in run_git(repo, "ls-tree", "-r", "--name-only", "main").split()

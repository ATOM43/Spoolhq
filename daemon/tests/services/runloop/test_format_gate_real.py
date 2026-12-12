"""The formatting repair end to end with a real formatter: ``ruff format``, already a dev
dependency, on a project whose agent wrote misformatted Python. The real gate runner and
integrator; only the agents are fakes."""

import importlib.util
import shlex
import sys
from pathlib import Path

import pytest

from spoolhq.services.gates import run_gates
from spoolhq.services.runloop import LocalIntegrator
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.conftest import fake_tool_cmd
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_integration import git
from tests.services.runloop.test_notes_files import run
from tests.services.runloop.test_smoke_gate import set_commands

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(importlib.util.find_spec("ruff") is None, reason="ruff isn't installed"),
]

RUFF = [Path(sys.executable).as_posix(), "-m", "ruff", "format", "--no-cache"]
FORMAT = shlex.join([*RUFF, "."])
FORMAT_CHECK = shlex.join([*RUFF, "--check", "."])


@pytest.mark.parametrize("check", [FORMAT_CHECK, None], ids=["format_check", "format_alone"])
def test_a_misformatted_project_is_repaired_by_ruff_without_spending_an_attempt(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
    check: str | None,
) -> None:
    passing = fake_tool_cmd("pass")
    set_commands(projects_dir, lint=passing, test=passing, format=FORMAT)
    if check:
        set_commands(projects_dir, format_check=check)
    # An empty ruff.toml keeps a user's own ruff config out of the project.
    written = {"hello.py": "x  =  1\n", "ruff.toml": ""}
    loop, _ = make_loop(
        [transcripts.implement(written)],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    loop.gates = run_gates

    run(loop)

    log = registry.get("demo").run_log
    (attempt,) = log.list_attempts(1)  # no attempt spent on formatting
    assert log.get_run(1).status is RunStatus.DONE
    assert len(loop.agents.implementer.calls) == 1  # type: ignore[attr-defined]
    # The repair runs only when the format gate failed first, so the class was format.
    assert attempt.repair == {
        "command": FORMAT,
        "status": "passed",
        "files": ["hello.py"],
        "gates_passed": True,
    }
    assert attempt.failure is None
    assert git(repo, "show", "main:hello.py") == "x = 1"

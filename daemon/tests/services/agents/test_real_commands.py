"""The command contract on the real backends (opt-in, uses a real model; T55).

Each installed backend named in ``SPOOLHQ_REAL_BACKENDS`` (``claude``, ``codex``;
comma-separated) runs a uv project's lint command in its real sandbox, with SpoolHQ's
policy, the network off and the offline uv settings, and must report the command's real
exit code (1: the project has a lint error), and a Rust project's ``just test`` with the
crates in a read-only folder (T128; exit code 0). The packages are installed first, outside
the sandbox, as the run loop's install does. Read at import, before the autouse ``home``
fixture clears ``SPOOLHQ_*``.
"""

import dataclasses
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    AgentRunner,
    Budget,
    ClaudeCliRunner,
    CodexCliRunner,
    ToolResult,
)
from spoolhq.services.gates import Bubblewrap
from tests.conftest import run_git
from tests.services.agents.test_contract import lint_failure
from tests.services.agents.test_real_cargo import rust_project

REAL = set(os.environ.get("SPOOLHQ_REAL_BACKENDS", "").split(","))
CODEX_MODEL = os.environ.get("SPOOLHQ_CODEX_MODEL")  # Codex never picks its own default
LINT = "uv run ruff check ."
PROMPT = (
    "Run this shell command once, exactly as written, from the current directory: {command} "
    "Don't change any file and don't run anything else. Then reply with only "
    "`exit code N`, where N is the command's exit code."
)
PYPROJECT = """\
[project]
name = "probe"
version = "0"
requires-python = ">=3.12"

[dependency-groups]
dev = ["ruff==0.17.1"]

[tool.uv]
package = false
"""
BACKENDS: dict[str, Callable[[], AgentRunner]] = {
    # A model a subscription can run without usage credits.
    "claude": lambda: ClaudeCliRunner(model="sonnet"),
    # The project is under pytest's temp folder; the sandbox itself is what's under test.
    "codex": lambda: CodexCliRunner(allow_temp_worktree=True, model=CODEX_MODEL),
}

pytestmark = [pytest.mark.real_agent, pytest.mark.integration]


def usable_runner(name: str) -> AgentRunner:
    if name not in REAL:
        pytest.skip(f"needs SPOOLHQ_REAL_BACKENDS={name}")
    if name == "codex" and not CODEX_MODEL:
        pytest.skip("needs SPOOLHQ_CODEX_MODEL")
    runner = BACKENDS[name]()
    if not runner.detect().usable:
        pytest.skip(f"{runner.name} is not installed, logged in and able to enforce the policy")
    return runner


@pytest.mark.parametrize("name", sorted(BACKENDS))
def test_the_backend_runs_the_lint_command_and_sees_its_exit_code(
    name: str, git_repo: Path, home: Path, tmp_path: Path
) -> None:
    runner = usable_runner(name)
    uv = shutil.which("uv")
    assert uv is not None
    (git_repo / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (git_repo / "app.py").write_text("import os\n", encoding="utf-8")  # F401: exit code 1
    subprocess.run([uv, "sync", "--quiet"], cwd=git_repo, check=True, timeout=300)  # noqa: S603
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    policy = AgentPolicy.for_worktree(git_repo, {"lint": LINT}, home, git_dir=git_repo / ".git")
    events: list[AgentEvent] = []
    result = runner.run(
        PROMPT.format(command=LINT),
        dataclasses.replace(policy, scratch_dir=scratch),
        Budget(max_turns=10, max_usd=None, max_tokens=None, timeout_s=600),
        on_event=events.append,
        cancel=threading.Event(),
    )
    assert lint_failure(runner.name, LINT, result, events) is None, result.summary
    assert "exit code 1" in result.summary.lower(), result.summary


@pytest.mark.parametrize("name", sorted(BACKENDS))
def test_the_backend_builds_and_tests_a_rust_project_offline(name: str, home: Path) -> None:
    runner = usable_runner(name)
    # Not in a temp folder: Codex's sandbox may write there, so nothing would be read-only.
    cache = Path.home() / ".cache"
    with tempfile.TemporaryDirectory(prefix="spoolhq-rust-", dir=cache) as folder:
        root = Path(folder)
        worktree, scratch = root / "wt", root / "scratch"
        scratch.mkdir()
        homes = Bubblewrap(home, root / "gate-cache").tool_homes
        if problem := rust_project(worktree, homes["CARGO_HOME"]):
            pytest.skip(problem)
        run_git(worktree, "init", "-q")
        policy = AgentPolicy.for_worktree(
            worktree, {"test": "just test"}, home, git_dir=home.parent / "main" / ".git"
        )
        events: list[AgentEvent] = []
        result = runner.run(
            PROMPT.format(command="just test"),
            policy.with_tools(scratch, homes),
            Budget(max_turns=10, max_usd=None, max_tokens=None, timeout_s=600),
            on_event=events.append,
            cancel=threading.Event(),
        )
        output = "\n".join(event.text for event in events if isinstance(event, ToolResult))
        assert lint_failure(runner.name, "just test", result, events) is None, result.summary
        assert "exit code 0" in result.summary.lower(), output
        assert "1 passed" in output

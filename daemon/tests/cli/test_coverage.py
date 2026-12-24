"""`spool coverage reset`: lowers the coverage mark for a person, and nothing else can."""

import ast
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

import spoolhq
from spoolhq.cli import app
from spoolhq.cli import coverage as coverage_cli
from spoolhq.core.config import load_settings
from spoolhq.services.gates import GateStatus, run_gates
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runs import (
    EventKind,
    RunLog,
    RunStatus,
    coverage_mark,
    mark_resets,
)
from tests.conftest import UNSANDBOXED, FixedClock, patch_module

runner = CliRunner()


def seed(workspace: Path, *totals: float) -> None:
    """One merged ticket per total."""
    with RunLog(workspace, clock=FixedClock(), daemon_instance="old") as log:
        for number, total in enumerate(totals, 1):
            run = log.start_run(f"T{number:02}")
            log.set_run_status(run.id, RunStatus.DONE)
            log.append_event(run.id, EventKind.INTEGRATE, {"commit": "a", "coverage": total})


def mark(workspace: Path) -> float | None:
    with RunLog.open_read_only(workspace) as log:
        return coverage_mark(log, 5).value


def resets(workspace: Path) -> int:
    with RunLog.open_read_only(workspace) as log:
        return len(mark_resets(log))


def test_a_reset_shows_both_marks_and_is_recorded_with_its_reason(workspace: Path) -> None:
    seed(workspace, 100, 98.84)
    args = ["coverage", "reset", "demo", "--yes", "--reason", "dropped the\nold importer"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "Coverage mark of 'demo': 100% (the best of the last 2 merges)",
        "After the reset: 98.84% (the last merge)",
        "Reset: 100% → 98.84%",
    ]
    assert mark(workspace) == 98.84

    # It is on the latest ticket run, and in the project's list of runs.
    shown = runner.invoke(app, ["runs", "show", "demo", "2"]).output
    assert "coverage reset: " in shown
    assert "100% → 98.84% (dropped the old importer)" in shown
    assert "coverage reset" not in runner.invoke(app, ["runs", "show", "demo", "1"]).output
    listed = runner.invoke(app, ["runs", "list", "demo"]).output
    assert "Coverage mark resets:" in listed
    assert "100% → 98.84% (dropped the old importer)" in listed


def test_a_reset_clears_a_mark_the_last_merge_set(workspace: Path, projects_dir: Path) -> None:
    """A ticket that deletes a well-tested module never merged, so the last merge is the
    high one: going back to it would change nothing."""
    seed(workspace, 99.4)
    result = runner.invoke(app, ["coverage", "reset", "demo", "--yes"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[1:] == [
        "After the reset: none, the next merge sets it",
        "Reset: 99.4% → none",
    ]
    assert mark(workspace) is None
    again = runner.invoke(app, ["coverage", "reset", "demo", "--yes"])
    assert (again.exit_code, resets(workspace)) == (0, 1)
    assert "nothing to reset" in again.output


def test_the_floor_is_named_when_the_mark_is_cleared(workspace: Path, projects_dir: Path) -> None:
    project = load_project("demo", projects_dir=projects_dir)
    project.gates.coverage_floor = 85
    save_project(project, projects_dir=projects_dir)
    seed(workspace, 99.4)
    result = runner.invoke(app, ["coverage", "reset", "demo", "--yes"])
    assert "the next merge sets it; until then only the floor (85%) applies" in result.output


def test_without_yes_or_a_terminal_nothing_is_reset(workspace: Path) -> None:
    seed(workspace, 100, 98.84)
    result = runner.invoke(app, ["coverage", "reset", "demo"], input="y\n")
    assert result.exit_code == 1
    assert "pass --yes to confirm" in result.output
    assert (mark(workspace), resets(workspace)) == (100, 0)


@pytest.mark.parametrize(("answer", "code", "after"), [("n\n", 1, 100), ("y\n", 0, 98.84)])
def test_a_terminal_is_asked(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, answer: str, code: int, after: float
) -> None:
    seed(workspace, 100, 98.84)
    terminal = type("Terminal", (), {"isatty": lambda self: True})()
    patch_module(monkeypatch, coverage_cli, "sys", stdin=terminal)
    result = runner.invoke(app, ["coverage", "reset", "demo"], input=answer)
    assert result.exit_code == code, result.output
    assert "Reset the mark?" in result.output
    assert mark(workspace) == after


def test_no_history_or_project(workspace: Path) -> None:
    result = runner.invoke(app, ["coverage", "reset", "demo", "--yes"])
    assert result.exit_code == 0
    assert result.output.strip() == "'demo' has no coverage mark; nothing to reset."
    assert runner.invoke(app, ["coverage", "reset", "nope", "--yes"]).exit_code == 1


# --- nothing in a run can do it -------------------------------------------------------------


def test_it_refuses_in_a_worktree(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seed(workspace, 100, 98.84)
    worktree = load_settings().worktrees_dir / "demo" / "T03"
    worktree.mkdir(parents=True)
    monkeypatch.chdir(worktree)
    result = runner.invoke(app, ["coverage", "reset", "demo", "--yes"])
    assert result.exit_code == 1
    assert "a run can't reset the coverage mark" in result.output
    assert mark(workspace) == 100


@pytest.mark.integration
def test_a_gate_command_cannot_reset_it(
    workspace: Path, projects_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real command, run as a project's test command: an agent can write a test that
    starts it. Gates drop SPOOLHQ_*, so the home folder points at this test's project."""
    user = tmp_path / "user"
    user.mkdir()
    projects_dir.rename(user / "spoolhq-projects")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(user))
    moved = user / "spoolhq-projects" / "demo"
    seed(moved, 100, 98.84)
    (tmp_path / "wt").mkdir()
    command = f'"{Path(sys.executable).as_posix()}" -m spoolhq coverage reset demo --yes'
    commands = {"install": None, "lint": None, "test": command}
    timeouts = {"install": 60, "lint": 60, "test": 60}
    result = run_gates(tmp_path / "wt", commands, timeouts, tmp_path / "logs", sandbox=UNSANDBOXED)
    test = next(r for r in result.results if r.name == "test")
    assert test.status is GateStatus.FAILED
    assert "a run can't reset the coverage mark" in test.excerpt
    assert (mark(moved), resets(moved)) == (100, 0)


def test_only_the_command_reaches_the_reset() -> None:
    """Every module of the package, so the API, the run loop, the gates and the agents: none
    but the command names the function, the event kind or its text."""
    root = Path(spoolhq.__file__).parent
    users = set()
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = (
                getattr(node, "id", None),
                getattr(node, "attr", None),
                getattr(node, "value", None) if isinstance(node, ast.Constant) else None,
                node.name if isinstance(node, ast.alias | ast.FunctionDef) else None,
            )
            if {"reset_mark", "COVERAGE_RESET", "coverage.reset"} & {
                name for name in names if isinstance(name, str)
            }:
                users.add(path.relative_to(root).as_posix())
    assert users == {
        "cli/coverage.py",
        "services/runs/__init__.py",
        "services/runs/coverage.py",
        "services/runs/model.py",
    }


@pytest.mark.integration
def test_no_api_route_lowers_it(run_project: Path, run_client: TestClient, token: str) -> None:
    """Calls every route but the deletes and the shutdown, the ones that start runs included."""
    seed(run_project, 100, 98.84)
    values = {"name": "demo", "ticket_id": "T07", "run_id": "1", "number": "1"}
    headers = {"Authorization": f"Bearer {token}"}
    body = {"coverage_mark": 1, "reason": "x", "kind": "coverage.reset"}
    called = 0
    for path, methods in run_client.get("/openapi.json", headers=headers).json()["paths"].items():
        for method in methods:
            url = path
            for name, value in values.items():
                url = url.replace(f"{{{name}}}", value)
            url = url.replace("{", "").replace("}", "")
            if method == "delete" or url.endswith("/shutdown"):
                continue
            sent = body if method in ("post", "put") else None
            run_client.request(method.upper(), url, json=sent, headers=headers)
            called += 1
    assert called > 40
    assert (mark(run_project), resets(run_project)) == (100, 0)

"""`spool gates run`."""

import functools
import json
import tempfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.cli import gates as gates_cli
from spoolhq.services.gates import Bubblewrap
from spoolhq.services.gates import sandbox as gate_sandbox
from spoolhq.services.gates.runner import FORMAT_WRITES_NOTE, NO_FORMAT_NOTE
from spoolhq.services.git import status_entries
from spoolhq.services.projects import load_project, save_project
from tests.conftest import fake_tool_cmd, patch_module

pytestmark = pytest.mark.integration

runner = CliRunner()


@pytest.fixture(autouse=True)
def temp_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The command's log folder goes under the test's tmp dir."""
    mkdtemp = functools.partial(tempfile.mkdtemp, dir=tmp_path)
    patch_module(monkeypatch, gates_cli, "tempfile", mkdtemp=mkdtemp)


def set_commands(workspace: Path, test_mode: str) -> dict[str, str]:
    commands = {
        "install": fake_tool_cmd("pass"),
        "lint": fake_tool_cmd("pass"),
        "test": fake_tool_cmd(test_mode),
    }
    path = workspace / "project.yaml"
    text = path.read_text(encoding="utf-8")
    for name, command in commands.items():
        text = text.replace(f"{name}: just {name}", f"{name}: {json.dumps(command)}")
    path.write_text(text, encoding="utf-8")
    return commands


def test_passing_gates_exit_0(workspace: Path, tmp_path: Path) -> None:
    commands = set_commands(workspace, "pass")

    result = runner.invoke(app, ["gates", "run", "demo", "--path", str(tmp_path)])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].startswith("logs: ")
    assert Path(lines[0].removeprefix("logs: "), "test.log").is_file()
    assert lines.pop(1) == "no sandbox: test"
    assert len(lines) == 7
    assert lines[2] == f"- format  {NO_FORMAT_NOTE}"
    assert lines[5] == "- smoke  not checked (no command declared)"
    assert lines[6] == "- ui_shell  not checked: the project has no UI spec"
    for line, name in zip([lines[1], *lines[3:5]], ("install", "lint", "test"), strict=True):
        assert line.startswith(f"✓ {name}  {commands[name]}  ")
        assert line.endswith(" s")


def test_failing_test_exits_1_with_the_test_names(workspace: Path, tmp_path: Path) -> None:
    commands = set_commands(workspace, "fail-test")

    result = runner.invoke(app, ["gates", "run", "demo", "--path", str(tmp_path)])

    assert result.exit_code == 1
    assert f"✗ test  {commands['test']}  exit 1  " in result.stdout
    assert "FAILED tests/test_math.py::test_add - assert 2 == 3" in result.stdout
    assert result.stdout.endswith(
        "failing tests:\n  tests/test_math.py::test_add\n  tests/test_math.py::test_sub\n"
    )


def test_a_broken_sandbox_runs_nothing_and_gives_the_fix(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_commands(workspace, "pass")
    broken = Bubblewrap(tmp_path / "home", tmp_path / "cache")
    monkeypatch.setattr(gates_cli.sandbox, "gate_sandbox", lambda project, home: broken)
    patch_module(monkeypatch, gate_sandbox, "shutil", which=lambda name: None)

    result = runner.invoke(app, ["gates", "run", "demo"])

    assert result.exit_code == 1
    assert "sandbox: bubblewrap" in result.stdout and "✓" not in result.stdout
    assert "`bwrap` is not on PATH. Install bubblewrap: `sudo dnf install" in result.stderr


def test_defaults_to_the_repository(workspace: Path, git_repo: Path) -> None:
    set_commands(workspace, "pass")
    result = runner.invoke(app, ["gates", "run", "demo"])
    assert result.exit_code == 0, result.output


def test_the_checkout_is_not_reformatted(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    set_commands(workspace, "pass")
    project = load_project("demo", projects_dir=projects_dir)
    project.commands.format = command = fake_tool_cmd("append", "hello.py")
    save_project(project, projects_dir=projects_dir)

    result = runner.invoke(app, ["gates", "run", "demo"])

    assert result.exit_code == 0, result.output
    assert f"- format  {command}  {FORMAT_WRITES_NOTE}" in result.stdout.splitlines()
    assert status_entries(git_repo) == []


def test_unknown_project_and_missing_folder(workspace: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["gates", "run", "nope"])
    assert result.exit_code == 1
    assert result.stderr.startswith("error: no project 'nope'")

    result = runner.invoke(app, ["gates", "run", "demo", "--path", str(tmp_path / "gone")])
    assert result.exit_code == 1
    assert result.stderr == f"error: not a folder: {tmp_path / 'gone'}\n"


def test_a_coverage_report_in_the_checkout_is_left_alone(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    set_commands(workspace, "pass")
    settings = load_project("demo", projects_dir=projects_dir)
    settings.gates.coverage_report = "coverage.xml"
    save_project(settings, projects_dir=projects_dir)
    (git_repo / "coverage.xml").write_text("mine", encoding="utf-8")
    result = runner.invoke(app, ["gates", "run", "demo"])
    assert result.exit_code == 0, result.output
    assert (git_repo / "coverage.xml").read_text(encoding="utf-8") == "mine"

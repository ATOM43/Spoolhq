"""A project whose plan is in its repository, in the CLI (T136)."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from tests.repo_plan import REPO_PLAN_ENV, commit_plan, make_repo_project, ticket_text

runner = CliRunner()


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(REPO_PLAN_ENV, "1")
    return make_repo_project(git_repo, projects_dir, {"tickets/T01-greet.md": ticket_text("T01")})


def test_it_lists_and_validates(workspace: Path) -> None:
    assert runner.invoke(app, ["project", "validate", "demo"]).exit_code == 0
    listed = runner.invoke(app, ["tickets", "list", "demo"])
    assert listed.exit_code == 0 and "Greet T01" in listed.output


def test_it_validates_the_shared_file(workspace: Path, git_repo: Path) -> None:
    commit_plan(git_repo, {"project.yaml": "run: {unattended: true}\n"})
    refused = runner.invoke(app, ["project", "validate", "demo"])
    assert refused.exit_code == 1
    assert ".spoolhq/project.yaml: run: belongs only on this machine" in refused.output


def test_without_the_variable_nothing_runs(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(REPO_PLAN_ENV)
    for command in (
        ["project", "validate", "demo"],
        ["tickets", "list", "demo"],
        ["plan", "approve", "demo"],
    ):
        result = runner.invoke(app, command)
        assert result.exit_code == 1
        assert "A plan in the repository isn't supported yet" in result.output


def test_an_approved_ticket_does_not_open_in_the_editor(workspace: Path) -> None:
    result = runner.invoke(app, ["tickets", "edit", "demo", "T01"], env={"EDITOR": "none"})
    assert result.exit_code == 1
    assert "Changing a plan in the repository isn't supported yet" in result.output

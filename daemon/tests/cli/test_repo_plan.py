"""A project whose plan is in its repository, in the CLI (T136)."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from tests.repo_plan import REPO_PLAN_ENV, commit_plan, make_repo_project

runner = CliRunner()


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(REPO_PLAN_ENV, "1")
    return make_repo_project(git_repo, projects_dir, {"project.yaml": ""})


def test_it_validates_both_files(workspace: Path, git_repo: Path) -> None:
    assert runner.invoke(app, ["project", "validate", "demo"]).exit_code == 0
    commit_plan(git_repo, {"project.yaml": "run: {unattended: true}\n"})
    refused = runner.invoke(app, ["project", "validate", "demo"])
    assert refused.exit_code == 1
    assert ".spoolhq/project.yaml: run: belongs only on this machine" in refused.output


def test_without_the_variable_nothing_runs(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(REPO_PLAN_ENV)
    for command in (["project", "validate", "demo"], ["plan", "approve", "demo"]):
        result = runner.invoke(app, command)
        assert result.exit_code == 1
        assert "A plan in the repository isn't supported yet" in result.output

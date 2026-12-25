"""``spool project delete``: the question, its answers, and a running daemon."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.core.config import ensure_home
from spoolhq.core.daemon_lock import acquire_daemon_lock

runner = CliRunner()
DELETE = ["project", "delete", "demo"]


def test_it_lists_what_goes_and_asks_for_the_name(workspace: Path, git_repo: Path) -> None:
    result = runner.invoke(app, DELETE, input="demo\n")
    assert result.exit_code == 0, result.output
    assert f"Deletes the workspace {workspace}" in result.output
    assert f"Keeps the repository {git_repo}" in result.output
    assert f"deleted {workspace}" in result.output
    assert "Project 'demo' deleted" in result.output
    assert not workspace.exists() and git_repo.exists()


@pytest.mark.parametrize("options", [[], ["--delete-repo"]])
@pytest.mark.parametrize("typed", ["Demo\n", ""])
def test_a_wrong_name_or_none_deletes_nothing(
    workspace: Path, git_repo: Path, options: list[str], typed: str
) -> None:
    result = runner.invoke(app, [*DELETE, *options], input=typed)
    assert result.exit_code == 1
    assert workspace.exists() and git_repo.exists()


def test_yes_skips_the_question_only_without_the_repository(
    workspace: Path, git_repo: Path
) -> None:
    asked = runner.invoke(app, [*DELETE, "--yes", "--delete-repo"], input="")
    assert asked.exit_code == 1 and workspace.exists()
    assert "it has no remote" in asked.output
    result = runner.invoke(app, [*DELETE, "--yes"])
    assert result.exit_code == 0, result.output
    assert not workspace.exists() and git_repo.exists()


def test_the_repository_too(workspace: Path, git_repo: Path) -> None:
    (git_repo / "new.txt").write_text("x", encoding="utf-8")
    result = runner.invoke(app, [*DELETE, "--delete-repo"], input="demo\n")
    assert result.exit_code == 0, result.output
    assert "warning: 1 uncommitted or untracked files" in result.output
    assert not workspace.exists() and not git_repo.exists()


def test_a_repository_that_may_not_go(workspace: Path) -> None:
    (workspace / "project.yaml").write_text("repo: [", encoding="utf-8")
    result = runner.invoke(app, [*DELETE, "--delete-repo"], input="demo\n")
    assert result.exit_code == 1 and "can't be deleted" in result.output
    assert workspace.exists()


def test_refused_while_the_daemon_runs(workspace: Path) -> None:
    with acquire_daemon_lock(ensure_home()):
        result = runner.invoke(app, [*DELETE, "--yes"])
    assert result.exit_code == 1 and "stop the daemon" in result.output
    assert workspace.exists()


@pytest.mark.parametrize("name", ["other", "../demo"])
def test_an_unknown_project(workspace: Path, name: str) -> None:
    result = runner.invoke(app, ["project", "delete", name, "--yes"])
    assert result.exit_code == 1 and "no project" in result.output

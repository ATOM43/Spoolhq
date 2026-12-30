"""A project whose plan is in its repository, in the CLI (T136)."""

import shlex
import sys
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest
from click.testing import Result
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.tickets import editor
from tests.conftest import patch_module, run_git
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


EDITOR = """\
import pathlib, sys
path = pathlib.Path(sys.argv[-1])
text = path.read_bytes().decode("utf-8")
path.write_bytes(text.replace(sys.argv[1], sys.argv[2]).encode("utf-8"))
"""


@pytest.fixture
def edit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``spool tickets edit demo T01`` with an editor that replaces ``old`` by ``new``."""
    script, temp = tmp_path / "editor.py", tmp_path / "temp"
    script.write_text(EDITOR, encoding="utf-8")
    temp.mkdir()
    mkdtemp = partial(tempfile.mkdtemp, dir=temp)
    patch_module(monkeypatch, editor, "tempfile", mkdtemp=mkdtemp)
    monkeypatch.delenv("VISUAL", raising=False)

    def run(old: str, new: str, answers: str = "") -> Result:
        args = [Path(sys.executable).as_posix(), script.as_posix(), old, new]
        command = ["tickets", "edit", "demo", "T01"]
        return runner.invoke(app, command, env={"EDITOR": shlex.join(args)}, input=answers)

    return run


def kept(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "temp").glob("spoolhq-edit-*/*.md"))


def test_the_editor_works_on_a_copy_and_saving_is_a_commit(
    workspace: Path, git_repo: Path, tmp_path: Path, edit: Callable[..., Result]
) -> None:
    result = edit("Say hello.", "Say hi.")
    assert result.exit_code == 0, result.output
    assert "Saved .spoolhq/tickets/T01-greet.md." in result.output
    assert run_git(git_repo, "log", "-1", "--format=%B", "main").strip() == "docs: edit T01"
    assert "Say hi." in run_git(git_repo, "show", "main:.spoolhq/tickets/T01-greet.md")
    assert kept(tmp_path) == [] and list((workspace / "tickets").iterdir()) == []
    tip = run_git(git_repo, "rev-parse", "main")
    assert edit("nothing", "x").exit_code == 0
    assert run_git(git_repo, "rev-parse", "main") == tip


@pytest.mark.parametrize("why", ["invalid", "dirty", "local", "changed"])
def test_an_edit_that_fails_stays_in_its_copy(
    workspace: Path, git_repo: Path, tmp_path: Path, edit: Callable[..., Result], why: str
) -> None:
    if why == "dirty":
        (git_repo / "mine.txt").write_text("x", encoding="utf-8")
    tip = run_git(git_repo, "rev-parse", "main")
    old, new, says = "Say hello.", "Say hi.", "uncommitted changes"
    if why == "invalid":
        old, new, says = "phase: 2", "phase: x", "phase: "
    elif why == "local":
        old, new = "phase: 2", "phase: 2\nstatus: done"
        says = "status: belongs only on this machine, not in the repository"
    elif why == "changed":
        old, new, says = "Say hello.", "Say hi.\n\n## Done when", "at least one checklist item"
        old = "- [ ] It says hello"
    result = edit(old, new, answers="n\n")
    assert result.exit_code == 1 and says in result.output
    (copy,) = kept(tmp_path)
    assert f"Your edit is in {copy}" in result.output
    assert new.splitlines()[0] in copy.read_text(encoding="utf-8")
    assert run_git(git_repo, "rev-parse", "main") == tip


def test_an_editor_that_does_not_start_leaves_no_copy(
    workspace: Path, tmp_path: Path, edit: Callable[..., Result]
) -> None:
    command = ["tickets", "edit", "demo", "T01"]
    result = runner.invoke(app, command, env={"EDITOR": "no-such-editor"})
    assert result.exit_code == 1 and "Nothing changed.\n" in result.output
    assert list((tmp_path / "temp").iterdir()) == []

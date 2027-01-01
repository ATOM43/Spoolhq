"""``spool project move-plan``: the question, its answers, and a running daemon."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.cli.client import ApiClient
from spoolhq.core.config import ensure_home
from spoolhq.core.daemon_lock import acquire_daemon_lock
from spoolhq.services.projects import init_project, plan_in
from spoolhq.services.projects.stayed import STAYED_FILE, keep_stayed
from tests.conftest import run_git, set_identity

runner = CliRunner()
INTO = ["project", "move-plan", "demo", "--to", "repository"]


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path) -> Path:
    set_identity(git_repo)
    return init_project("demo", git_repo, projects_dir=projects_dir).path


def test_it_asks_first(workspace: Path, git_repo: Path) -> None:
    tip = run_git(git_repo, "rev-parse", "main")
    keep_stayed(workspace, "the repository had uncommitted changes.")
    result = runner.invoke(app, INTO, input="n\n")
    assert result.exit_code == 1 and "nothing was moved" in result.output
    assert "  .spoolhq/project.yaml\n" in result.output and "If it is public" in result.output
    assert run_git(git_repo, "rev-parse", "main") == tip and not plan_in(workspace).in_repository
    assert (workspace / STAYED_FILE).exists()

    result = runner.invoke(app, INTO, input="y\n")
    assert result.exit_code == 0, result.output
    assert "The plan of 'demo' is in the repository" in result.output
    assert plan_in(workspace).in_repository

    back = runner.invoke(app, [*INTO[:-1], "machine", "--yes"])
    assert back.exit_code == 0 and "Move the plan?" not in back.output
    assert not plan_in(workspace).in_repository and not (workspace / STAYED_FILE).exists()


def test_what_it_cannot_do(workspace: Path, git_repo: Path) -> None:
    (git_repo / "mine.txt").write_text("x", encoding="utf-8")
    result = runner.invoke(app, [*INTO, "--yes"])
    assert result.exit_code == 1 and "uncommitted changes" in result.output
    unknown = runner.invoke(app, ["project", "move-plan", "no", "--to", "machine", "--yes"])
    assert unknown.exit_code == 1 and "no project 'no'" in unknown.output
    assert runner.invoke(app, [*INTO[:-1], "moon"]).exit_code == 2


def test_a_daemon_that_starts_meanwhile(workspace: Path) -> None:
    with acquire_daemon_lock(ensure_home()):  # it doesn't answer yet
        result = runner.invoke(app, [*INTO, "--yes"])
    assert result.exit_code == 1 and "the daemon is starting or stopping" in result.output
    assert not plan_in(workspace).in_repository


@pytest.mark.parametrize("problem", [None, "Cancel the run first"])
def test_a_running_daemon_does_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, problem: str | None
) -> None:
    sent: list[tuple[str, str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        sent.append((request.method, str(request.url.copy_with(host="x", port=None)), body))
        if request.method == "POST":
            return httpx.Response(204)
        found = {"question": "Really?", "files": [".spoolhq/\x1b[2J"], "problem": problem}
        return httpx.Response(200, json=found)

    def client(*_: Any, **__: Any) -> ApiClient:
        return ApiClient("http://127.0.0.1", "t", transport=httpx.MockTransport(answer))

    monkeypatch.setattr(ApiClient, "from_settings", client)
    result = runner.invoke(app, [*INTO, "--yes"])
    path = "http://x/api/projects/demo/plan/move"
    asked = ("GET", f"{path}?to=repository", None)
    if problem is not None:
        assert result.exit_code == 1 and problem in result.output and sent == [asked]
        return
    assert result.exit_code == 0 and "\x1b" not in result.output
    assert sent == [asked, ("POST", path, {"to": "repository"})]
    assert not plan_in(workspace).in_repository  # the CLI itself moved nothing

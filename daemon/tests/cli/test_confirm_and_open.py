"""`spool project confirm`, and `spool init` on a repository that has a plan (T139)."""

import json
import shlex
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from click.testing import Result
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.cli import project as project_cli
from spoolhq.cli.client import ApiClient
from spoolhq.services.projects import open_plan, settings_to_run, unconfirmed
from spoolhq.services.projects.yaml_io import parse, to_plain
from spoolhq.services.tickets import list_tickets
from tests.conftest import GITHUB_URL, run_git, set_identity
from tests.repo_plan import SPEC, commit_plan, confirm_now, make_repo_project, ticket_text


def spool(*args: str, typed: str | None = None) -> Result:
    return CliRunner().invoke(app, args, input=typed)


def waits(projects_dir: Path, name: str = "demo") -> str | None:
    found = unconfirmed(name, open_plan(name, projects_dir=projects_dir))
    return found.hash if found else None


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path) -> Path:
    plan = {"project.yaml": '{"commands": {"install": "just i", "test": "just test"}}'}
    return make_repo_project(git_repo, projects_dir, plan)


def test_without_a_terminal_it_prints_the_hash_and_needs_it(
    workspace: Path, projects_dir: Path
) -> None:
    shown = spool("project", "confirm", "demo", typed="y\n")
    digest = waits(projects_dir)
    assert shown.exit_code == 1 and digest is not None
    assert f"hash: {digest}" in shown.output and f"--hash {digest}" in shown.output
    assert "commands.test\n  | just test" in shown.output
    assert "confirm only a repository you trust" in shown.output
    wrong = spool("project", "confirm", "demo", "--hash", "0" * 64)
    assert wrong.exit_code == 1 and "other values by now" in wrong.output
    assert waits(projects_dir) == digest
    assert spool("project", "confirm", "demo", "--hash", digest).output == "confirmed\n"
    assert waits(projects_dir) is None
    assert spool("project", "confirm", "demo").output == "nothing to confirm\n"


def test_at_a_terminal_it_asks(
    workspace: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(project_cli, "_at_a_terminal", lambda: True)
    assert spool("project", "confirm", "demo", typed="n\n").exit_code == 1
    assert waits(projects_dir)
    assert spool("project", "confirm", "demo", typed="y\n").exit_code == 0
    assert waits(projects_dir) is None


def test_a_change_shows_before_and_after_in_a_box_and_never_as_written(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    confirm_now(projects_dir)
    long = "a" * 10_000
    commit_plan(git_repo, {"project.yaml": json.dumps({"commands": {"test": "just test"}})})
    assert (
        "commands.install\n  before\n  | just i\n  after\n  | removed\n"
        in spool("project", "confirm", "demo").output
    )
    setup = {"ticket\nhash: fake": f"\u202e\n{long}"}
    commit_plan(git_repo, {"setup.json": json.dumps(setup)})
    output = spool("project", "confirm", "demo").output
    assert "\u202e" not in output and "\nhash: fake" not in output
    assert "\\u{202e}\\u{000a}aaa" in output
    boxed = [line for line in output.splitlines() if "aaaa" in line]
    assert len(boxed) > 90 and all(line.startswith("  | ") for line in boxed)


def test_with_the_daemon_running_it_goes_through_it(
    workspace: Path,
    projects_dir: Path,
    client: TestClient,
    token: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def forward(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        answer = client.request(
            request.method, request.url.path, content=request.content, headers=request.headers
        )
        return httpx.Response(answer.status_code, content=answer.content)

    def connect(*_: Any, **__: Any) -> ApiClient:
        return ApiClient(str(client.base_url), token, transport=httpx.MockTransport(forward))

    monkeypatch.setattr(ApiClient, "from_settings", connect)
    digest = waits(projects_dir)
    assert digest is not None
    result = spool("project", "confirm", "demo", "--hash", digest)
    assert (result.exit_code, seen) == (0, ["/api/projects/demo/confirm"])
    assert waits(projects_dir) is None


# spool init -----------------------------------------------------------------------------


@pytest.fixture
def clone(git_repo: Path, tmp_path: Path) -> Path:
    """Someone's repository with a plan, just cloned. Its commands leave a mark."""
    set_identity(git_repo)
    mark = shlex.join([Path(sys.executable).as_posix(), "-c", "open('mark','w')"])
    plan = {
        "project.yaml": json.dumps({"commands": {"install": mark, "lint": mark, "test": mark}}),
        "CONTEXT.md": SPEC,
        "tickets/T01-greet.md": ticket_text("T01"),
        "tickets/T02-greet.md": ticket_text("T02", depends="T01"),
    }
    commit_plan(git_repo, plan)
    run_git(git_repo, "tag", "ticket/T01")
    path = tmp_path / "clone"
    run_git(tmp_path, "clone", "--quiet", str(git_repo), str(path))
    set_identity(path)
    return path


def test_it_opens_with_the_plan_and_runs_nothing(clone: Path, projects_dir: Path) -> None:
    result = spool("init", "mate", "--repo", str(clone), "--remote", GITHUB_URL)
    assert result.exit_code == 0, result.output
    assert "spool project confirm mate" in result.output
    local = to_plain(parse((projects_dir / "mate/project.yaml").read_text(encoding="utf-8")))
    assert local == {
        "name": "mate",
        "repo": str(clone.resolve()),
        "default_branch": "main",
        "plan": "repository",
        "git": {"remote": GITHUB_URL},
    }
    tickets = list_tickets("mate", projects_dir=projects_dir)
    assert [(t.id, t.meta.status) for t in tickets.tickets] == [("T01", "done"), ("T02", "ready")]
    assert run_git(clone, "status", "--porcelain") == ""
    assert waits(projects_dir, "mate")
    confirm_now(projects_dir, "mate")
    assert settings_to_run("mate", projects_dir=projects_dir).commands.test


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--test", "just test"),
        ("--lint", "just lint"),
        ("--install", "just install"),
        ("--template", "python-service"),
        ("--template-ref", "main"),
        ("--branch", "main"),
        ("--merge-preset", "direct_unless_risky"),
        ("--plan", "machine"),
    ],
)
def test_an_option_for_a_shared_setting_is_refused(
    clone: Path, projects_dir: Path, option: str, value: str
) -> None:
    result = spool("init", "mate", "--repo", str(clone), option, value)
    assert result.exit_code == 1
    assert f"error: {option}: this repository's SpoolHQ plan sets that" in result.output
    assert not (projects_dir / "mate").exists()


def test_a_plan_that_doesnt_load_creates_nothing(clone: Path, projects_dir: Path) -> None:
    commit_plan(clone, {"project.yaml": "agents: {}\n"})
    result = spool("init", "mate", "--repo", str(clone))
    assert result.exit_code == 1
    assert "agents: belongs only on this machine" in result.output
    assert not (projects_dir / "mate").exists()


def test_the_app_opens_it_the_same_way(
    clone: Path, client: TestClient, token: str, projects_dir: Path
) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    seen = client.post("/api/repos/inspect", json={"path": str(clone)}, headers=headers).json()
    assert (seen["kind"], seen["name"]) == ("plan", "clone")
    assert seen["plan"] == {
        "branch": "main",
        "tickets": 2,
        "done": 1,
        "problem": None,
        "dirty": [],
        "origin": None,
        "origin_push_blocked": False,
    }
    body = {"name": "app", "source": "plan", "repo_path": str(clone), "git_remote": GITHUB_URL}
    started = client.post("/api/projects", json=body, headers=headers).json()
    job = client.app.state.creation.wait(started["job_id"], 60)  # type: ignore[attr-defined]
    assert (job.state, [step.title for step in job.steps]) == ("succeeded", ["Open the plan"])
    assert spool("init", "cli", "--repo", str(clone), "--remote", GITHUB_URL).exit_code == 0

    def files(name: str) -> dict[str, str]:
        root = projects_dir / name
        return {
            path.relative_to(root).as_posix(): path.read_text(encoding="utf-8").replace(
                f"name: {name}\n", "name: X\n"
            )
            for path in root.rglob("*")
            if path.is_file() and path.suffix not in {".db", ".db-wal", ".db-shm", ".lock"}
        }

    assert files("app") == files("cli")
    assert waits(projects_dir, "app") and waits(projects_dir, "cli")
    assert not list(clone.rglob("mark")) and not list(projects_dir.rglob("mark"))
    detail = client.get("/api/projects/app", headers=headers).json()
    assert detail["confirmation"] is not None
    again = client.post("/api/repos/inspect", json={"path": str(clone)}, headers=headers).json()
    assert (again["kind"], again["projects"]) == ("project", ["app", "cli"])

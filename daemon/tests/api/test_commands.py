"""Checking and saving the stack commands over the API (T170)."""

import hashlib
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.services.projects import (
    Commands,
    init_project,
    load_project,
    save_project,
    unconfirmed,
)
from tests.conftest import fake_tool_cmd, run_git
from tests.repo_plan import (
    commit_plan,
    confirm_now,
    make_repo_project,
    open_plan_now,
    snapshot,
)

URL = "/api/projects/demo/commands/check"
SETTINGS = "/api/projects/demo/settings"
PASS, FAIL = fake_tool_cmd("pass"), fake_tool_cmd("fail-test")


@pytest.fixture
def auth(client: TestClient, token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def machine(git_repo: Path, projects_dir: Path) -> Path:
    path = init_project("demo", git_repo, projects_dir=projects_dir).path
    project = load_project("demo", projects_dir=projects_dir)
    project.commands = Commands(test=FAIL)
    save_project(project, projects_dir=projects_dir)
    return path


def ended(client: TestClient, auth: dict[str, str]) -> dict[str, Any]:
    deadline = time.monotonic() + 30
    while (check := client.get(URL, headers=auth).json())["state"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    result: dict[str, Any] = check
    return result


def save(client: TestClient, auth: dict[str, str], tag: str, **commands: str) -> Any:
    settings = client.get(SETTINGS, headers=auth).json()["settings"]
    body = {"settings": {**settings, "commands": {**settings.get("commands", {}), **commands}}}
    return client.put(SETTINGS, headers={**auth, "If-Match": tag}, json=body)


def tag_of(client: TestClient, auth: dict[str, str]) -> str:
    return str(client.get(SETTINGS, headers=auth).headers["ETag"])


@pytest.mark.integration
def test_check_the_commands(
    client: TestClient, auth: dict[str, str], machine: Path, git_repo: Path
) -> None:
    assert client.get(URL, headers=auth).json() is None
    assert client.post(f"{URL}/cancel", headers=auth).json() is None
    started = client.post(URL, headers=auth, json={})
    assert (started.status_code, started.json()["commands"]) == (202, {"test": FAIL})
    check = ended(client, auth)
    assert (check["state"], [r["status"] for r in check["results"]]) == ("done", ["failed"])
    (entry,) = client.get("/api/projects/demo", headers=auth).json()["commands_check"]
    assert (entry["gate"], entry["command"], entry["status"]) == ("test", FAIL, "failed")

    both = {"commands": {"install": fake_tool_cmd("marker", "made.txt"), "test": PASS}}
    assert client.post(URL, headers=auth, json=both).status_code == 202
    assert [r["gate"] for r in ended(client, auth)["results"]] == ["install", "test"]
    assert run_git(git_repo, "status", "--porcelain", "--ignored") == ""
    # The saved command is still the failing one.
    assert client.get("/api/projects/demo", headers=auth).json()["commands_check"]

    client.post(URL, headers=auth, json={"commands": {"test": fake_tool_cmd("sleep")}})
    again = client.post(URL, headers=auth, json={})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "conflict")
    assert client.post(f"{URL}/cancel", headers=auth).json()["state"] == "stopped"


def test_what_the_check_refuses(
    client: TestClient, auth: dict[str, str], machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.post(URL, json={}).status_code == 401
    missing = client.post("/api/projects/nope/commands/check", headers=auth, json={})
    assert missing.status_code == 404
    shell = client.post(URL, headers=auth, json={"commands": {"lint": "a && b"}})
    assert (shell.status_code, shell.json()["error"]["field"]) == (422, "commands.lint")
    assert client.post(URL, headers=auth, json={"gate": "x"}).status_code == 422
    loop = client.app.state.runloop  # type: ignore[attr-defined]
    monkeypatch.setattr(loop, "active", lambda project: True)
    busy = client.post(URL, headers=auth, json={})
    assert busy.status_code == 409
    assert "a run is going on" in busy.json()["error"]["message"]


def test_save_commands_on_the_machine(
    client: TestClient,
    auth: dict[str, str],
    machine: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = tag_of(client, auth)
    assert save(client, auth, old, test=PASS).status_code == 200
    assert load_project("demo", projects_dir=projects_dir).commands.test == PASS
    stale = save(client, auth, old, test=FAIL)
    assert (stale.status_code, stale.json()["error"]["code"]) == (412, "edit_conflict")
    shell = save(client, auth, tag_of(client, auth), lint="a; b")
    assert shell.status_code == 422 and "commands.lint" in shell.text
    loop = client.app.state.runloop  # type: ignore[attr-defined]
    monkeypatch.setattr(loop, "active", lambda project: True)
    running = save(client, auth, tag_of(client, auth), test=FAIL)
    assert running.status_code == 409
    assert running.json()["error"]["message"].startswith("A run is using the commands")
    assert save(client, auth, tag_of(client, auth)).status_code == 200  # other settings still go
    assert load_project("demo", projects_dir=projects_dir).commands.test == PASS


def test_a_save_repairs_a_file_that_does_not_load(
    client: TestClient, auth: dict[str, str], machine: Path, projects_dir: Path
) -> None:
    good = client.get(SETTINGS, headers=auth).json()
    data = (machine / "project.yaml").read_bytes() + b"nope: 1\n"
    (machine / "project.yaml").write_bytes(data)
    headers = {**auth, "If-Match": f'"{hashlib.sha256(data).hexdigest()}"'}
    assert client.put(SETTINGS, headers=headers, json=good).status_code == 200
    assert load_project("demo", projects_dir=projects_dir).commands.test == FAIL


def test_save_commands_in_the_repository(
    client: TestClient, auth: dict[str, str], git_repo: Path, projects_dir: Path
) -> None:
    workspace = make_repo_project(git_repo, projects_dir, {"project.yaml": "commands: {}\n"})
    confirm_now(projects_dir)
    old, before = tag_of(client, auth), run_git(git_repo, "rev-list", "--count", "main")
    assert save(client, auth, old, lint=PASS, test=PASS).status_code == 200
    assert int(run_git(git_repo, "rev-list", "--count", "main")) == int(before) + 1
    assert unconfirmed("demo", open_plan_now(projects_dir)) is None  # saving confirms it
    assert save(client, auth, old, test=FAIL).json()["error"]["code"] == "edit_conflict"

    (git_repo / "mine.txt").write_text("x", encoding="utf-8")
    kept = snapshot(workspace, git_repo)
    dirty = save(client, auth, tag_of(client, auth), test=FAIL)
    assert dirty.status_code == 409 and "mine.txt" in dirty.json()["error"]["message"]
    assert snapshot(workspace, git_repo) == kept


def test_a_save_confirms_only_what_it_changed(
    client: TestClient, auth: dict[str, str], git_repo: Path, projects_dir: Path
) -> None:
    make_repo_project(git_repo, projects_dir, {"project.yaml": "commands: {}\n"})
    theirs = f"commands:\n  install: {FAIL}\n"
    commit_plan(git_repo, {"project.yaml": theirs})
    assert save(client, auth, tag_of(client, auth), test=PASS).status_code == 200
    first = unconfirmed("demo", open_plan_now(projects_dir))
    assert first is not None and first.first  # nothing was confirmed yet: all of it is asked

    confirm_now(projects_dir)
    commit_plan(git_repo, {"project.yaml": f"commands:\n  install: {PASS}\n  test: {PASS}\n"})
    assert save(client, auth, tag_of(client, auth), test=FAIL).status_code == 200
    waiting = unconfirmed("demo", open_plan_now(projects_dir))
    assert waiting is not None
    assert [change.name for change in waiting.changes] == ["commands.install"]
    assert client.post(URL, headers=auth, json={}).json()["error"]["code"] == "not_confirmed"


def test_a_daemon_that_died_during_the_check(
    machine: Path, git_repo: Path, home: Path, token: str
) -> None:
    from spoolhq.api import create_app
    from spoolhq.core.config import load_settings

    left = home / "worktrees" / "demo" / "T00"
    run_git(git_repo, "worktree", "add", "--detach", "--quiet", str(left), "HEAD")
    settings = load_settings()
    app = create_app(settings, token=token)
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as fresh:
        assert fresh.get("/api/projects/demo", headers=headers).status_code == 200
    assert not left.exists()
    assert run_git(git_repo, "worktree", "list", "--porcelain").count("worktree ") == 1

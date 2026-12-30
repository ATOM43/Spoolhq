"""A project whose plan is in its repository, through the API (T136)."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.services.projects import init_project
from tests.conftest import GITHUB_URL, run_git
from tests.repo_plan import (
    REPO_PLAN_ENV,
    SPEC,
    commit_plan,
    local_settings,
    make_repo_project,
    snapshot,
    ticket_text,
    write_local,
)


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(REPO_PLAN_ENV, "1")
    files = {
        "project.yaml": "commands:\n  test: just test\n",
        "CONTEXT.md": SPEC,
        "tickets/T01-greet.md": ticket_text("T01"),
    }
    return make_repo_project(git_repo, projects_dir, files)


@pytest.fixture
def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_settings_and_spec_can_be_read(
    workspace: Path, git_repo: Path, client: TestClient, auth: dict[str, str]
) -> None:
    first = client.get("/api/projects/demo/settings", headers=auth)
    assert first.json()["settings"]["commands"] == {"test": "just test"}
    assert client.get("/api/projects/demo/spec", headers=auth).json() == {"content": SPEC}
    commit_plan(git_repo, {"project.yaml": "commands:\n  test: just check\n"})
    second = client.get("/api/projects/demo/settings", headers=auth)
    assert second.headers["ETag"] != first.headers["ETag"]


def subjects(repo: Path) -> list[str]:
    return run_git(repo, "log", "--format=%s", "main").splitlines()


def test_settings_are_saved_together_or_not_at_all(
    workspace: Path, git_repo: Path, client: TestClient, auth: dict[str, str]
) -> None:
    url = "/api/projects/demo/settings"
    read = client.get(url, headers=auth)
    headers = {**auth, "If-Match": read.headers["ETag"]}
    settings: dict[str, Any] = read.json()["settings"]
    both = {**settings, "commands": {"test": "true"}, "run": {"integration": "hold"}}
    (git_repo / "mine.txt").write_text("x", encoding="utf-8")
    before = snapshot(workspace, git_repo)
    refused = client.put(url, headers=headers, json={"settings": both})
    assert refused.status_code == 409
    assert "uncommitted changes" in refused.json()["error"]["message"]
    assert snapshot(workspace, git_repo) == before
    (git_repo / "mine.txt").unlink()

    saved = client.put(url, headers=headers, json={"settings": both})
    assert saved.status_code == 200, saved.text
    assert saved.json()["settings"]["run"] == {"integration": "hold"}
    assert saved.json()["settings"]["commands"] == {"test": "true"}
    assert subjects(git_repo)[0] == "docs: edit the shared settings"
    assert saved.headers["ETag"] == client.get(url, headers=auth).headers["ETag"]
    assert client.put(url, headers=headers, json={"settings": both}).status_code == 412


def test_the_spec_is_saved_with_a_commit(
    workspace: Path, git_repo: Path, client: TestClient, auth: dict[str, str]
) -> None:
    url = "/api/projects/demo/spec"
    headers = {**auth, "If-Match": client.get(url, headers=auth).headers["ETag"]}
    saved = client.put(url, headers=headers, json={"content": "new\n"})
    assert saved.status_code == 200, saved.text
    assert subjects(git_repo)[0] == "docs: edit the spec"
    again = client.get(url, headers=auth)
    assert again.json() == {"content": "new\n"}
    assert again.headers["ETag"] == saved.headers["ETag"]
    assert client.put(url, headers=headers, json={"content": "old"}).status_code == 412


def test_an_approved_ticket_is_edited_with_a_commit(
    workspace: Path, git_repo: Path, client: TestClient, auth: dict[str, str]
) -> None:
    url = "/api/projects/demo/tickets/T01"
    read = client.get(url, headers=auth)
    body = {"meta": {**read.json()["meta"], "title": "Other"}, "body": read.json()["body"]}
    headers = {**auth, "If-Match": read.headers["ETag"]}
    saved = client.put(url, headers=headers, json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["meta"]["title"] == "Other"
    assert subjects(git_repo)[0] == "docs: edit T01"
    assert saved.headers["ETag"] == client.get(url, headers=auth).headers["ETag"]
    assert client.put(url, headers=headers, json=body).status_code == 412

    headers["If-Match"] = saved.headers["ETag"]
    body["meta"]["status"] = "draft"
    refused = client.put(url, headers=headers, json=body)
    message = "T01 is approved and in the repository; edit it instead"
    assert (refused.status_code, refused.json()["error"]["message"]) == (409, message)


def test_a_project_that_cannot_be_read_says_so_and_others_load(
    workspace: Path,
    git_repo: Path,
    projects_dir: Path,
    client: TestClient,
    auth: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_project("other", git_repo, projects_dir=projects_dir)

    def problems() -> dict[str, Any]:
        listed = client.get("/api/projects", headers=auth)
        assert listed.status_code == 200, listed.text
        return {project["name"]: project["settings_error"] for project in listed.json()}

    assert problems() == {"demo": None, "other": None}
    state = workspace / ".spoolhq" / "ticket-state.json"
    state.parent.mkdir(exist_ok=True)
    state.write_text("{", encoding="utf-8")
    damaged = problems()["demo"]
    assert damaged["file"] == str(state)
    assert damaged["message"].startswith(f"{state} is damaged")
    assert client.get("/api/projects/demo/tickets", headers=auth).status_code == 409
    state.unlink()

    commit_plan(git_repo, {"project.yaml": "agents: {}\n"})
    assert problems()["demo"] == {
        "file": str(git_repo / ".spoolhq" / "project.yaml"),
        "field": None,
        "message": ".spoolhq/project.yaml: agents: belongs only on this machine",
    }

    monkeypatch.delenv(REPO_PLAN_ENV)
    commit_plan(git_repo, dict.fromkeys(["project.yaml", "CONTEXT.md", "tickets/T01-greet.md"]))
    found = problems()
    assert found["other"] is None
    assert found["demo"]["message"].endswith("the default branch has no .spoolhq/ with a plan")
    detail = client.get("/api/projects/demo", headers=auth)
    assert detail.status_code == 200 and detail.json()["next_ticket"] is None
    refused = client.get("/api/projects/demo/tickets", headers=auth)
    assert refused.status_code == 409
    run = client.post("/api/projects/demo/run/all", headers=auth)
    assert run.status_code == 409
    assert "has no .spoolhq/ with a plan" in run.json()["error"]["message"]


def test_the_project_says_which_tickets_are_done_and_which_tag_isnt_pushed(
    workspace: Path, git_repo: Path, client: TestClient, auth: dict[str, str]
) -> None:
    write_local(workspace, local_settings(git_repo, git={"remote": GITHUB_URL}))
    # As after a delivery whose tag GitHub refused; nothing here can reach a network.
    run_git(git_repo, "tag", "ticket/T01")
    run_git(git_repo, "update-ref", "refs/spoolhq/remote/main", "main")
    shown = client.get("/api/projects/demo", headers=auth).json()
    assert (shown["done"], shown["total"]) == (1, 1)
    assert shown["tags_problem"] == (
        "The tag of T01 isn't on GitHub yet; SpoolHQ tries again after the next merge"
    )
    run_git(git_repo, "update-ref", "refs/spoolhq/tags/T01", "ticket/T01")
    assert client.get("/api/projects/demo", headers=auth).json()["tags_problem"] is None

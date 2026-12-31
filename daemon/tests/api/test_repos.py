"""``POST /api/repos/inspect``: what a folder is, and what a repo in it already has."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import run_git
from tests.repo_plan import commit_plan

pytestmark = pytest.mark.usefixtures("git_identity")


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_inspect_a_repo(client: TestClient, token: str, git_repo: Path) -> None:
    (git_repo / "justfile").write_text("install:\n\ttrue\ntest:\n\ttrue\n", encoding="utf-8")
    (git_repo / ".claude").mkdir()
    (git_repo / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    run_git(git_repo, "remote", "add", "origin", "https://github.com/o/r.git")
    response = client.post("/api/repos/inspect", json={"path": str(git_repo)}, headers=auth(token))
    assert response.status_code == 200
    found = response.json()
    code = found.pop("code")
    assert found == {
        "kind": "code",
        "path": str(git_repo.resolve()),
        "name": "repo",
        "projects": [],
        "plan": None,
        "root": None,
    }
    assert code == {
        "branch": "main",
        "clean": False,
        "dirty": ["?? .claude/", "?? justfile"],
        "origin": "https://github.com/o/r.git",
        "commands": {
            "install": "just install",
            "lint": None,
            "test": "just test",
            "source": "justfile",
        },
        "agent_settings": [".claude/settings.json"],
        "notes_missing": ["PROGRESS.md", "DECISIONS.md"],
        "notes_dir": ".",
        "branch_notice": None,
        "origin_push_blocked": False,
    }


@pytest.mark.parametrize("kind", ["code", "plan"])
@pytest.mark.parametrize("pushurl", ["DISABLED", "https://user:s3cret@github.com/me/fork.git"])
def test_inspect_a_guarded_origin_without_its_login(
    client: TestClient,
    token: str,
    git_repo: Path,
    caplog: pytest.LogCaptureFixture,
    pushurl: str,
    kind: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    if kind == "plan":
        commit_plan(git_repo, {"project.yaml": "{}\n"})
    run_git(git_repo, "remote", "add", "origin", "https://user:s3cret@github.com/acme/demo.git")
    run_git(git_repo, "config", "remote.origin.pushurl", pushurl)
    response = client.post("/api/repos/inspect", json={"path": str(git_repo)}, headers=auth(token))
    assert response.status_code == 200
    assert response.json()[kind]["origin"] == "https://github.com/acme/demo.git"
    assert response.json()[kind]["origin_push_blocked"] is True
    assert "s3cret" not in response.text + caplog.text


def test_a_refused_path_names_the_path_field(client: TestClient, token: str) -> None:
    response = client.post("/api/repos/inspect", json={"path": "code/demo"}, headers=auth(token))
    assert response.status_code == 422
    body = response.json()["error"]
    assert (body["field"], body["message"]) == ("path", "Use an absolute path")


def test_inspect_needs_the_token(client: TestClient, git_repo: Path) -> None:
    assert client.post("/api/repos/inspect", json={"path": str(git_repo)}).status_code == 401

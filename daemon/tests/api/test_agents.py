"""``GET /api/agents``: the same data as ``spool agents``."""

import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.api import create_app
from spoolhq.api.routers import agents as agents_router
from spoolhq.core.config import load_settings
from spoolhq.services.agents import BackendInfo, FakeRunner
from spoolhq.services.agents.endpoint import token_var
from spoolhq.services.codegraph import Status
from tests.conftest import AGENT_FIXTURES, FakeBackend


class Detected:
    def detect(self) -> BackendInfo:
        return BackendInfo(
            name="claude-code-cli",
            installed=True,
            version="2.1.316",
            logged_in=True,
            auth_method="claude.ai",
            billing="subscription",
            policy_enforceable=True,
            reason=None,
        )


def test_agents_lists_backends_and_graphify(
    client: TestClient, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agents_router, "available_runners", lambda: [Detected()])
    monkeypatch.setattr(agents_router, "status", lambda home: Status("ready", "0.9.92", 44))
    body = client.get("/api/agents", headers={"Authorization": f"Bearer {token}"}).json()
    assert body["backends"][0]["name"] == "claude-code-cli"
    assert body["backends"][0]["usable"] is True
    assert body["graphify"] == {"state": "ready", "version": "0.9.92", "size": 44}

    monkeypatch.setattr(agents_router, "status", lambda home: Status("unavailable"))
    body = client.get("/api/agents", headers={"Authorization": f"Bearer {token}"}).json()
    assert body["graphify"] == {"state": "unavailable", "version": None, "size": None}
    assert body["fake_runner"] is None


def test_agents_reports_the_fake_runner(token: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agents_router, "available_runners", lambda: [])
    settings = load_settings()
    app = create_app(settings, token=token, fake_runner="happy")
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        body = client.get("/api/agents", headers={"Authorization": f"Bearer {token}"}).json()
    assert body["fake_runner"] == "happy"


def test_agents_needs_the_token(client: TestClient) -> None:
    response = client.get("/api/agents")
    assert (response.status_code, response.json()["error"]["code"]) == (401, "unauthorized")


def _worktrees(repo: Path) -> str:
    argv = ["git", "worktree", "list"]
    return subprocess.run(argv, cwd=repo, capture_output=True, text=True, check=True).stdout  # noqa: S603


def _files(folder: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(folder)): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file() and ".git" not in p.parts
    }


def test_models_for_a_cli_backend_are_the_shipped_list(run_client: TestClient, token: str) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    url = "/api/projects/demo/agents/models"
    body = run_client.get(url, params={"backend": "claude-code-cli"}, headers=headers).json()
    assert body["source"] == "shipped" and body["models"] and body["version"]
    assert run_client.get(url, params={"backend": "x"}, headers=headers).status_code == 422
    missing = run_client.get(
        url.replace("demo", "nope"), params={"backend": "codex-cli"}, headers=headers
    )
    assert missing.status_code == 404


def test_a_model_test_returns_no_secret_and_leaves_the_project_alone(
    run_client: TestClient,
    token: str,
    run_project: Path,
    git_repo: Path,
    fake_backend: FakeBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-endpoint-secret-0123456789"  # noqa: S105 - a test value
    monkeypatch.setenv(token_var("claude-code-cli"), secret)
    fake_backend("claude-code-cli", FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl"))
    before = _files(run_project)
    worktrees = _worktrees(git_repo)
    repo = _files(git_repo)
    response = run_client.post(
        "/api/projects/demo/agents/test",
        json={
            "backend": "claude-code-cli",
            "model": "claude-opus-5-5",
            "base_url": "https://llm.example.com",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.json() == {
        "outcome": "works",
        "message": "It works, but claude-code-cli used claude-test-model, not claude-opus-5-5",
        "model_requested": "claude-opus-5-5",
        "model_used": "claude-test-model",
    }
    assert secret not in response.text and token not in response.text
    assert "project.yaml" not in response.text
    assert _files(run_project) == before
    assert _worktrees(git_repo) == worktrees
    assert _files(git_repo) == repo


def test_a_model_test_with_no_model_names_the_field(run_client: TestClient, token: str) -> None:
    response = run_client.post(
        "/api/projects/demo/agents/test",
        json={"backend": "codex-cli"},
        headers={"Authorization": f"Bearer {token}"},
    )
    body = response.json()
    assert body["outcome"] == "no_model" and body["model_used"] is None
    assert "agents.backends.codex-cli.model" in body["message"]


def test_the_default_of_new_projects_has_the_same_suggestions_and_test(
    client: TestClient, token: str
) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    found = client.get("/api/agents/models", params={"backend": "claude-code-cli"}, headers=headers)
    assert found.json()["source"] == "shipped" and found.json()["models"]
    unknown = client.get("/api/agents/models", params={"backend": "x"}, headers=headers)
    assert unknown.status_code == 422
    tried = client.post("/api/agents/test", json={"backend": "codex-cli"}, headers=headers)
    assert tried.json()["outcome"] == "no_model"


def test_a_model_test_takes_an_effort_and_refuses_one_the_backend_lacks(
    client: TestClient, token: str, fake_backend: FakeBackend
) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    fake_backend("codex-cli", FakeRunner(AGENT_FIXTURES / "error.jsonl"))

    def test(**body: str) -> Any:
        body = {"backend": "codex-cli", "model": "m", **body}
        return client.post("/api/agents/test", json=body, headers=headers)

    assert test(effort="low").json()["message"] == (
        "codex-cli or its endpoint did not answer with m at effort low"
    )
    refused = test(effort="max")
    assert (refused.status_code, refused.json()["error"]["field"]) == (422, "effort")
    assert refused.json()["error"]["message"] == (
        "codex-cli has no level 'max'; use low, medium, high or xhigh"
    )
    assert test(effort="low", base_url="http://localhost:11434").status_code == 422


def test_each_backend_lists_its_effort_levels(client: TestClient, token: str) -> None:
    found = client.get("/api/agents", headers={"Authorization": f"Bearer {token}"}).json()
    levels = {backend["name"]: backend["effort_levels"] for backend in found["backends"]}
    assert levels["codex-cli"] == ["low", "medium", "high", "xhigh"]
    assert levels["claude-code-cli"] == levels["claude-agent-sdk"]
    assert levels["claude-code-cli"][-1] == "max"

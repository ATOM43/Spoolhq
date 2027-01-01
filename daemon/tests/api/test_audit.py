"""The routes of an audit, in the whole app: what goes on refuses it, and it refuses the rest."""

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.api import create_app
from spoolhq.core.config import load_settings
from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import Agents
from tests.conftest import DASHBOARD_PLAN, commit_file, fake_tool_cmd, run_git
from tests.services.audit.conftest import AWS

BASE = "/api/projects/demo"
AUDITED = "it is being audited"
pytestmark = pytest.mark.integration


@pytest.fixture
def api(run_project: Path, git_repo: Path, token: str) -> Iterator[TestClient]:
    """``demo`` with a secret, and agents that never end."""
    commit_file(git_repo, "app.py", f'k = "{AWS}"\n', "code")
    settings = load_settings()
    slow = FakeRunner(DASHBOARD_PLAN, stall_s=60)
    app = create_app(settings, token=token, agents=Agents(slow, slow, planner=slow))
    url = f"http://127.0.0.1:{settings.port}"
    with TestClient(app, base_url=url, headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def commands(projects_dir: Path, **commands: str) -> None:
    project = load_project("demo", projects_dir=projects_dir)
    for name, command in commands.items():
        setattr(project.commands, name, command)
    save_project(project, projects_dir=projects_dir)


def finished(api: TestClient) -> dict[str, Any]:
    for _ in range(1_500):
        view: dict[str, Any] = api.get(f"{BASE}/audit").json()
        if view["job"]["state"] != "running":
            return view
        time.sleep(0.02)
    raise AssertionError("the audit did not end")


def test_start_read_and_compare(api: TestClient, git_repo: Path) -> None:
    empty = {"job": None, "report": None, "comparison": None}
    assert api.get(f"{BASE}/audit").json() == empty
    started = api.post(f"{BASE}/audit")
    assert started.status_code == 202 and started.json()["state"] == "running"
    view = finished(api)
    assert (view["job"]["state"], view["comparison"]) == ("succeeded", None)
    assert [part["name"] for part in view["report"]["parts"]][:2] == ["files", "secrets"]
    assert AWS not in str(view)
    commit_file(git_repo, "app.py", "k = 1\n", "better")
    api.post(f"{BASE}/audit")
    change = finished(api)["comparison"]
    assert change["number"] == 1 and [item["kind"] for item in change["gone"]] == ["secret"]
    runs = api.get(f"{BASE}/runs", params={"kind": "audit"}).json()["items"]
    assert [run["kind"] for run in runs] == ["audit", "audit"]


def test_needs_the_token_and_a_project(api: TestClient) -> None:
    assert api.get(f"{BASE}/audit", headers={"Authorization": "Bearer no"}).status_code == 401
    assert api.get("/api/projects/nobody/audit").status_code == 404
    assert api.post("/api/projects/nobody/audit").status_code == 404
    assert api.post(f"{BASE}/audit/cancel").status_code == 404


def refusal(answer: Any) -> str:
    assert answer.status_code == 409, answer.text
    message: str = answer.json()["error"]["message"]
    return message


def test_an_audit_refuses_everything_else(api: TestClient, projects_dir: Path) -> None:
    commands(projects_dir, install=fake_tool_cmd("sleep"))
    api.post(f"{BASE}/audit")
    assert AUDITED in refusal(api.post(f"{BASE}/audit"))
    assert AUDITED in refusal(api.post(f"{BASE}/run/next"))
    assert AUDITED in refusal(api.post(f"{BASE}/plan/generate", json={}))
    assert AUDITED in refusal(api.post(f"{BASE}/context/draft", json={"replace": True}))
    assert AUDITED in refusal(api.post(f"{BASE}/commands/check", json={}))
    assert AUDITED in refusal(api.post(f"{BASE}/delete", json={}))
    assert api.post(f"{BASE}/audit/cancel").json()["state"] == "cancelled"
    assert finished(api)["report"] is None


def test_everything_else_refuses_an_audit(
    api: TestClient, projects_dir: Path, git_repo: Path
) -> None:
    commands(projects_dir, install=fake_tool_cmd("sleep"))
    api.post(f"{BASE}/commands/check", json={})
    assert refusal(api.post(f"{BASE}/audit")) == "Wait until checking the commands is finished"
    api.post(f"{BASE}/commands/check/cancel")

    assert api.post(f"{BASE}/context/draft", json={"replace": True}).status_code == 202
    assert refusal(api.post(f"{BASE}/audit")) == "Wait until describing the project is finished"
    api.post(f"{BASE}/context/draft/cancel")

    started = api.post(f"{BASE}/plan/generate", json={})
    assert started.status_code == 202, started.text
    assert "plan" in refusal(api.post(f"{BASE}/audit")).lower()
    api.post(f"{BASE}/plan/cancel")

    run_git(git_repo, "reset", "--quiet", "--hard")
    run = api.post(f"{BASE}/run/next")
    assert run.status_code < 300, run.text
    assert refusal(api.post(f"{BASE}/audit")) == "Cancel the run first"

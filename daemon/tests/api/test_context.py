"""The routes of ``CONTEXT.md``'s state: draft it from the code, read, cancel and confirm."""

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.api import create_app
from spoolhq.core.config import load_settings
from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects.context_state import DESCRIBED
from spoolhq.services.runloop import Agents
from tests.conftest import AGENT_FIXTURES, commit_file
from tests.repo_plan import confirm_now, make_repo_project
from tests.services.runloop.test_describing import ANSWER, FEATURE, TOLD, said

BASE = "/api/projects/demo"


@pytest.fixture
def planner(tmp_path: Path) -> FakeRunner:
    return FakeRunner(said(tmp_path / "answer.jsonl"))


@pytest.fixture
def api(
    git_repo: Path, planner: FakeRunner, token: str, projects_dir: Path
) -> Iterator[TestClient]:
    """``demo`` with code, and a plan in its repository that has a test command."""
    make_repo_project(git_repo, projects_dir, {"project.yaml": "commands: {test: just test}\n"})
    commit_file(git_repo, "app.py", "print('hello')\n", "code")
    confirm_now(projects_dir)
    settings = load_settings()
    other = FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl")
    app = create_app(settings, token=token, agents=Agents(other, other, planner=planner))
    url = f"http://127.0.0.1:{settings.port}"
    with TestClient(app, base_url=url, headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def finished(api: TestClient) -> dict[str, Any]:
    for _ in range(600):
        view: dict[str, Any] = api.get(f"{BASE}/context").json()
        if view["job"]["state"] != "running":
            return view
        time.sleep(0.02)
    raise AssertionError("the job did not end")


def brief(api: TestClient) -> tuple[dict[str, Any], bool]:
    project = api.get(BASE).json()
    return project["context"], project["has_spec"]


def test_draft_edit_and_confirm(api: TestClient) -> None:
    assert brief(api) == ({"state": "missing", "offered": True, "described": False}, False)
    started = api.post(f"{BASE}/context/draft", json={})
    assert started.status_code == 202
    assert started.json()["state"] == "running" and started.json()["step"] == "graphify"
    view = finished(api)
    assert (view["job"]["state"], view["job"]["error"], view["job"]["kept"]) == (
        "succeeded",
        None,
        False,
    )
    assert (view["state"], view["edited"], view["commits_to"], view["pushes"]) == (
        "unconfirmed",
        False,
        "main",
        False,
    )
    assert view["unconfirmed"] == [{"claim": "It says goodbye", "source": None, "why": "No code"}]
    assert (view["shortened"], view["left_out"]) == ([], [])
    assert (view["planner_backend"], view["planner_model"]) == ("claude-code-cli", None)
    assert view["planner_effort"] is None
    assert brief(api) == ({"state": "unconfirmed", "offered": True, "described": True}, False)
    spec = api.get(f"{BASE}/spec")
    assert TOLD in spec.json()["content"] and spec.headers["etag"] == view["etag"]

    edited = spec.json()["content"] + "\nMine.\n"
    saved = api.put(
        f"{BASE}/spec", json={"content": edited}, headers={"If-Match": spec.headers["etag"]}
    )
    assert saved.status_code == 200
    refused = api.post(f"{BASE}/context/draft", json={})
    assert refused.status_code == 409 and "would replace" in refused.text
    old = api.post(f"{BASE}/context/confirm", json={"etag": view["etag"]})
    assert old.status_code == 412 and old.json()["error"]["current"]["content"] == edited
    done = api.post(f"{BASE}/context/confirm", json={"etag": saved.headers["etag"]})
    assert done.status_code == 200
    assert (done.json()["state"], done.json()["unconfirmed"]) == ("confirmed", [])
    assert brief(api) == ({"state": "confirmed", "offered": False, "described": True}, True)

    plan = api.post(f"{BASE}/plan/generate")
    assert plan.status_code == 409 and plan.json()["error"]["message"] == DESCRIBED
    drafted = api.post(f"{BASE}/tickets/draft", json={"request": "add an export"})
    assert drafted.status_code == 202, drafted.text  # "Describe it" works


def test_what_was_shortened(api: TestClient, planner: FakeRunner, tmp_path: Path) -> None:
    what = f"First {'a' * 300}. Second {'b' * 300}."
    answer = {**ANSWER, "features": [{**FEATURE, "what": what}]}
    planner.transcripts = (said(tmp_path / "long.jsonl", answer),)
    api.post(f"{BASE}/context/draft", json={})
    view = finished(api)
    assert view["shortened"] == [{"name": "Greet", "what": what}] and view["left_out"] == []
    done = api.post(f"{BASE}/context/confirm", json={"etag": view["etag"]}).json()
    assert (done["shortened"], done["left_out"]) == ([], [])


def test_cancel_and_confirm_while_it_runs(api: TestClient, planner: FakeRunner) -> None:
    assert api.post(f"{BASE}/context/draft/cancel").status_code == 404
    assert api.post(f"{BASE}/context/confirm", json={"etag": "x"}).status_code == 412
    planner.stall_s = 60
    api.post(f"{BASE}/context/draft", json={})
    view = api.get(f"{BASE}/context").json()
    early = api.post(f"{BASE}/context/confirm", json={"etag": view["etag"]})
    assert early.status_code == 409 and "being drafted" in early.text
    move = api.get(f"{BASE}/plan/move", params={"to": "machine"})
    assert "describing the project" in move.text  # as a deletion, which asks the same
    assert api.post(f"{BASE}/context/draft/cancel").json()["state"] == "cancelled"
    empty = api.post(f"{BASE}/context/confirm", json={"etag": view["etag"]})
    assert empty.status_code == 409 and "nothing to confirm" in empty.text


def test_an_unknown_project(api: TestClient) -> None:
    assert api.get("/api/projects/nope/context").status_code == 404
    assert api.post("/api/projects/nope/context/draft", json={}).status_code == 404


def test_the_token_is_required(api: TestClient) -> None:
    api.headers.pop("Authorization")
    assert api.get(f"{BASE}/context").status_code == 401

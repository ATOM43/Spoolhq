"""What the app learns about existing code without a test command (T171)."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.services.projects import Commands, load_project, save_project
from spoolhq.services.stack.setup import SETUP_FILE
from tests.api.test_projects import auth
from tests.conftest import write_code
from tests.services.planner.test_store import write

pytestmark = pytest.mark.usefixtures("git_identity")


def detail(client: TestClient, token: str) -> dict[str, Any]:
    response = client.get("/api/projects/demo", headers=auth(token))
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()
    return found


def test_it_can_be_planned_or_says_why_not(
    client: TestClient, token: str, code_project: Path, git_repo: Path
) -> None:
    found = detail(client, token)
    assert (found["setup_refusal"], found["idle"], found["waiting_commands"]) == (None,) * 3
    write(code_project / "tickets", "T01", status="ready")
    assert detail(client, token)["idle"]["message"].startswith("Plan new work first")
    write_code(git_repo, {"poetry.lock": ""})
    found = detail(client, token)
    reason = (
        "SpoolHQ can't set up tests for this project itself: it uses Poetry."
        " Set the test command in Settings"
    )
    assert found["setup_refusal"] == reason
    assert (found["idle"]["code"], found["idle"]["message"]) == ("no_commands", reason)
    plan = client.post("/api/projects/demo/plan/generate", headers=auth(token))
    assert (plan.status_code, plan.json()["error"]["message"]) == (409, reason)


def test_the_commands_that_a_ticket_sets_up(
    client: TestClient, token: str, code_project: Path, projects_dir: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    commands = Commands(
        install="just install", lint="make lint", test="just test", lock="just lock"
    )
    save_project(settings.model_copy(update={"commands": commands}), projects_dir=projects_dir)
    write(code_project / "tickets", "T01", status="ready")
    data = {"ticket": "T01", "languages": ["python"], "dependencies": {"python": []}}
    file = code_project / SETUP_FILE
    file.parent.mkdir(exist_ok=True)
    file.write_text(json.dumps(data), encoding="utf-8")
    assert detail(client, token)["waiting_commands"] is None  # a new stack's
    file.write_text(json.dumps({**data, "existing": True}), encoding="utf-8")
    assert detail(client, token)["waiting_commands"] == {
        "ticket": "T01",
        "commands": ["install", "test", "lock"],
    }
    next((code_project / "tickets").glob("T01*")).unlink()
    write(code_project / "tickets", "T01", status="done")
    assert detail(client, token)["waiting_commands"] is None

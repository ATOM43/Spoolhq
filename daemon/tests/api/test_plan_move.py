"""Moving a plan through the daemon: the routes, and that nothing else works meanwhile."""

import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.services.moving import move_plan
from spoolhq.services.projects import plan_in
from spoolhq.services.projects.open_move import MOVE_FILE, write_move
from spoolhq.services.projects.stayed import STAYED_FILE, keep_stayed
from spoolhq.services.runloop import RunLoopError, planning
from spoolhq.services.runloop import moving as plan_moves
from tests.api.test_deletion import app_client, auth, delete, state, stop_agent
from tests.conftest import run_git, set_identity
from tests.repo_plan import commit_plan

__all__ = ["app_client", "stop_agent"]  # fixtures

pytestmark = pytest.mark.integration
URL = "/api/projects/demo"
MOVE = f"{URL}/plan/move"
INTO = {"to": "repository"}


def message(answer: Any) -> str:
    assert answer.status_code == 409, answer.text
    return str(answer.json()["error"]["message"])


def test_the_routes_need_the_token_a_project_and_a_place(
    app_client: TestClient, token: str
) -> None:
    assert app_client.get(MOVE, params=INTO).status_code == 401
    assert app_client.post(MOVE, json=INTO).status_code == 401
    other = "/api/projects/other/plan/move"
    assert app_client.get(other, params=INTO, headers=auth(token)).status_code == 404
    assert app_client.post(other, json=INTO, headers=auth(token)).status_code == 404
    assert app_client.post(MOVE, json={"to": "moon"}, headers=auth(token)).status_code == 422


def test_it_asks_moves_and_moves_back(
    app_client: TestClient, token: str, run_project: Path, git_repo: Path
) -> None:
    set_identity(git_repo)
    asked = app_client.get(MOVE, params=INTO, headers=auth(token)).json()
    assert (asked["now"], asked["to"], asked["problem"]) == ("machine", "repository", None)
    assert asked["question"].startswith("SpoolHQ commits the plan to main: ")
    assert ".spoolhq/project.yaml" in asked["files"] and asked["tickets"] > 0
    before = app_client.get(f"{URL}/tickets", headers=auth(token)).json()

    assert app_client.post(MOVE, json=INTO, headers=auth(token)).status_code == 204
    assert plan_in(run_project).in_repository
    assert app_client.get(f"{URL}/tickets", headers=auth(token)).json()["tickets"][0]["id"]
    problem = app_client.get(MOVE, params=INTO, headers=auth(token)).json()["problem"]
    assert problem == "The plan of 'demo' is already in the repository"
    assert message(app_client.post(MOVE, json=INTO, headers=auth(token))) == problem

    assert app_client.post(MOVE, json={"to": "machine"}, headers=auth(token)).status_code == 204
    assert app_client.get(f"{URL}/tickets", headers=auth(token)).json() == before
    assert not state(app_client).runs.held("demo")


WHY = "<b>no</b> /a/very/long/path"


def stayed(client: TestClient, token: str) -> str | None:
    plan = client.get(URL, headers=auth(token)).json()["plan"]
    return None if plan["stayed"] is None else str(plan["stayed"])


def test_why_the_plan_stayed_is_said_until_it_moved(
    app_client: TestClient, token: str, run_project: Path, git_repo: Path
) -> None:
    set_identity(git_repo)
    assert stayed(app_client, token) is None  # a project from before
    keep_stayed(run_project, WHY)
    assert stayed(app_client, token) == WHY
    for to in ("repository", "machine"):  # and not again when it comes back
        app_client.post(MOVE, json={"to": to}, headers=auth(token)).raise_for_status()
        assert stayed(app_client, token) is None


def test_nothing_is_said_while_the_plan_is_in_the_repository(
    app_client: TestClient, token: str, run_project: Path, git_repo: Path
) -> None:
    set_identity(git_repo)
    app_client.post(MOVE, json=INTO, headers=auth(token)).raise_for_status()
    keep_stayed(run_project, WHY)
    assert stayed(app_client, token) is None


def test_dismissing_ends_it_for_good(app_client: TestClient, token: str, run_project: Path) -> None:
    dismiss = f"{URL}/plan/stayed/dismiss"
    keep_stayed(run_project, WHY)
    assert app_client.post(dismiss).status_code == 401
    assert stayed(app_client, token) == WHY
    for _ in range(2):  # a second window may do it too
        assert app_client.post(dismiss, headers=auth(token)).status_code == 204
        assert stayed(app_client, token) is None
    assert not (run_project / STAYED_FILE).exists()
    other = "/api/projects/other/plan/stayed/dismiss"
    assert app_client.post(other, headers=auth(token)).status_code == 404


@pytest.mark.parametrize("damage", ["", "not json", "[]", '{"reason": 1}', "\udcff"])
def test_a_damaged_reason_says_nothing(
    app_client: TestClient, token: str, run_project: Path, damage: str
) -> None:
    keep_stayed(run_project, WHY)
    (run_project / STAYED_FILE).write_bytes(damage.encode("utf-8", "surrogateescape"))
    assert stayed(app_client, token) is None


@pytest.mark.parametrize(
    ("path", "body", "why"),
    [
        ("run/next", None, "Cancel the run first"),
        ("plan/generate", None, "Cancel planning first"),
        ("tickets/draft", {"request": "more"}, "Wait until drafting the ticket is finished"),
    ],
)
def test_work_that_is_going_on_refuses_it(
    app_client: TestClient, token: str, path: str, body: Any, why: str, run_project: Path
) -> None:
    app_client.post(f"{URL}/{path}", json=body, headers=auth(token)).raise_for_status()
    assert app_client.get(MOVE, params=INTO, headers=auth(token)).json()["problem"] == why
    assert message(app_client.post(MOVE, json=INTO, headers=auth(token))) == why
    assert not plan_in(run_project).in_repository
    assert not state(app_client).runs.held("demo")


def test_nothing_starts_during_a_move(
    app_client: TestClient,
    token: str,
    git_repo: Path,
    run_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_identity(git_repo)
    inside, go_on = threading.Event(), threading.Event()

    def slow(*args: Any, **more: Any) -> None:
        inside.set()
        assert go_on.wait(30)
        move_plan(*args, **more)

    monkeypatch.setattr(plan_moves, "move_plan", slow)
    monkeypatch.setattr(planning, "cases_to_write", lambda *args, **kwargs: ["T07"])
    codes: list[int] = []

    def move() -> None:
        codes.append(app_client.post(MOVE, json=INTO, headers=auth(token)).status_code)

    thread = threading.Thread(target=move)
    thread.start()
    try:
        assert inside.wait(30)
        for path, body in (("run/next", None), ("plan/generate", None), ("tickets/draft", {})):
            body = {"request": "more"} if body == {} else body
            refused = app_client.post(f"{URL}/{path}", json=body, headers=auth(token))
            assert "the plan is being moved" in message(refused)
        assert "the plan is being moved" in message(delete(app_client, token))
        assert "the plan is being moved" in message(
            app_client.post(MOVE, json=INTO, headers=auth(token))
        )
        with pytest.raises(RunLoopError, match="the plan is being moved"):
            state(app_client).plans._start_cases("demo", run_project, ("T07",))
    finally:
        go_on.set()
        thread.join(30)
    assert codes == [204] and plan_in(run_project).in_repository
    assert run_git(git_repo, "log", "-1", "--format=%s", "main").startswith("docs: move SpoolHQ's")


def detail(client: TestClient, token: str) -> Any:
    answer = client.get(URL, headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()


def where(place: str, open_move: str | None = None, gone: bool = False) -> dict[str, Any]:
    return {"place": place, "open_move": open_move, "gone": gone, "stayed": None}


def test_the_project_says_where_its_plan_is(
    app_client: TestClient, token: str, git_repo: Path, run_project: Path
) -> None:
    set_identity(git_repo)
    assert detail(app_client, token)["plan"] == where("machine")
    write_move(run_project, "repository", {})
    assert detail(app_client, token)["plan"] == where("machine", "repository")
    # A move that is going on wasn't cut short.
    assert state(app_client).runs.hold("demo", "the plan is being moved")
    assert detail(app_client, token)["plan"] == where("machine")
    state(app_client).runs.release("demo")
    app_client.post(MOVE, json=INTO, headers=auth(token)).raise_for_status()
    assert detail(app_client, token)["plan"] == where("repository")
    write_move(run_project, "machine", {})
    assert detail(app_client, token)["plan"] == where("repository", "machine")


def test_a_plan_that_is_gone_is_told_from_other_errors(
    app_client: TestClient, token: str, git_repo: Path, run_project: Path
) -> None:
    set_identity(git_repo)
    app_client.post(MOVE, json=INTO, headers=auth(token)).raise_for_status()
    commit_plan(git_repo, {"project.yaml": "limits: [\n"})
    found = detail(app_client, token)
    assert found["settings_error"] and found["plan"] == where("repository")

    run_git(git_repo, "rm", "-r", "--quiet", ".spoolhq")
    run_git(git_repo, "commit", "--quiet", "--no-verify", "-m", "moved out")
    found = detail(app_client, token)
    assert found["plan"] == where("repository", gone=True)
    assert "no longer in the repository" in found["settings_error"]["message"]

    (run_project / "project.yaml").write_text("name: [\n", encoding="utf-8", newline="\n")
    found = detail(app_client, token)
    assert found["settings_error"] and found["plan"] == where("machine")


def test_a_damaged_move_is_an_error_that_names_its_file(
    app_client: TestClient, token: str, run_project: Path
) -> None:
    path = run_project / MOVE_FILE
    path.parent.mkdir(exist_ok=True)
    path.write_text("{", encoding="utf-8", newline="\n")
    found = detail(app_client, token)
    assert found["plan"] == where("machine")
    assert found["settings_error"]["file"] == str(path)
    assert found["settings_error"]["message"].startswith(f"{path} is damaged")

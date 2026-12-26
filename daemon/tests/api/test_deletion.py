"""Deleting a project over the API: the report, every refusal, races, and what is gone after."""

import logging
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.api import create_app
from spoolhq.core.config import load_settings
from spoolhq.devtools.fake_runner import SCENARIOS_DIR
from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.creation import Job
from spoolhq.services.projects import init_project, load_project
from spoolhq.services.runloop import Agents, RunLoopError, roles
from spoolhq.services.runloop.model import Active, Flags
from spoolhq.services.runloop.planning import _Job
from spoolhq.services.runs import RunStatus
from spoolhq.services.scheduler import apply_transition
from tests.api.test_events import close_code, connect
from tests.conftest import AGENT_FIXTURES, REVIEW_FIXTURES, run_git
from tests.services.runloop.conftest import Hooked

URL = "/api/projects/demo"


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def stop_agent() -> Iterator[threading.Event]:
    """Agents work until this is set."""
    event = threading.Event()
    yield event
    event.set()


@pytest.fixture
def app_client(run_project: Path, token: str, stop_agent: threading.Event) -> Iterator[TestClient]:
    def wait(policy: AgentPolicy) -> None:
        stop_agent.wait(30)

    agents = Agents(
        implementer=Hooked(FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl"), wait),
        reviewer=FakeRunner(REVIEW_FIXTURES / "approve.jsonl"),
        planner=Hooked(FakeRunner(SCENARIOS_DIR / "plan.jsonl"), wait),
    )
    settings = load_settings()
    app = create_app(settings, token=token, agents=agents)
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        yield client
        stop_agent.set()


def state(client: TestClient) -> Any:
    return client.app.state  # type: ignore[attr-defined]


def delete(client: TestClient, token: str, **body: Any) -> Any:
    return client.post(f"{URL}/delete", json=body, headers=auth(token))


def assert_refused(client: TestClient, token: str, project: Path, message: str) -> None:
    before = sorted(project.rglob("*"))
    answer = delete(client, token)
    assert (answer.status_code, answer.json()["error"]["message"]) == (409, message)
    assert sorted(project.rglob("*")) == before
    assert not state(client).runs.held("demo")


def test_the_routes_need_the_token_and_a_project(client: TestClient, token: str) -> None:
    assert client.get(f"{URL}/deletion").status_code == 401
    assert client.post(f"{URL}/delete", json={}).status_code == 401
    assert client.get(f"{URL}/deletion", headers=auth(token)).status_code == 404
    assert delete(client, token).status_code == 404


def test_the_report_then_the_deletion(
    app_client: TestClient, token: str, run_project: Path, git_repo: Path
) -> None:
    app_client.get("/api/projects", headers=auth(token))
    found = app_client.get(f"{URL}/deletion", headers=auth(token)).json()
    assert found == {
        "name": "demo",
        "workspace": str(run_project),
        "repo": str(git_repo),
        "tickets": 1,
        "worktrees": 0,
        "kept": 0,
        "repo_problem": None,
        "uncommitted": 0,
        "has_remote": False,
        "unpushed": None,
    }
    answer = delete(app_client, token)
    assert answer.json() == {"deleted": [str(run_project)], "left": []}
    assert not run_project.exists() and git_repo.exists()
    assert state(app_client).runs.projects == []
    assert app_client.get("/api/projects", headers=auth(token)).json() == []
    assert app_client.get(URL, headers=auth(token)).status_code == 404

    init_project("demo", git_repo, projects_dir=run_project.parent)
    again = app_client.get(URL, headers=auth(token)).json()
    assert (again["total"], again["latest_seq"], again["run"]) == (0, 0, None)


def test_the_repository_only_with_the_name(
    app_client: TestClient, token: str, run_project: Path, git_repo: Path
) -> None:
    refused = delete(app_client, token, delete_repo=True, confirm_name="dem")
    assert (refused.status_code, refused.json()["error"]["field"]) == (409, "confirm_name")
    assert run_project.exists() and git_repo.exists()
    # The app never says which folder.
    assert delete(app_client, token, repo="/tmp/x").status_code == 422  # noqa: S108
    answer = delete(app_client, token, delete_repo=True, confirm_name="demo")
    assert answer.json()["deleted"] == [str(run_project), str(git_repo)]
    assert not git_repo.exists()


def test_a_running_and_a_paused_run_refuse_it(
    app_client: TestClient, token: str, run_project: Path
) -> None:
    app_client.post(f"{URL}/run/next", headers=auth(token)).raise_for_status()
    refused = delete(app_client, token)
    assert (refused.status_code, refused.json()["error"]["message"]) == (
        409,
        "Cancel the run first",
    )
    loop = state(app_client).runloop
    loop._active["other"] = Active("T01", 1, Flags())  # paused: no thread
    assert loop.active("other")
    del loop._active["other"]


def test_planning_refuses_it(
    app_client: TestClient, token: str, run_project: Path, stop_agent: threading.Event
) -> None:
    (run_project / "CONTEXT.md").write_text("# Objective\nMore.\n", encoding="utf-8")
    app_client.post(f"{URL}/plan/generate", headers=auth(token)).raise_for_status()
    refused = delete(app_client, token)
    assert refused.json()["error"]["message"] == "Cancel planning first"
    stop_agent.set()
    state(app_client).plans.wait("demo", 30)
    assert delete(app_client, token).status_code == 200


def test_drafting_refuses_it(app_client: TestClient, token: str, run_project: Path) -> None:
    body = {"request": "more"}
    app_client.post(f"{URL}/tickets/draft", json=body, headers=auth(token)).raise_for_status()
    refused = delete(app_client, token)
    assert refused.json()["error"]["message"] == "Wait until drafting the ticket is finished"


def test_acceptance_cases_and_creation_refuse_it(
    app_client: TestClient, token: str, run_project: Path, stop_agent: threading.Event
) -> None:
    thread = threading.Thread(target=stop_agent.wait, args=(30,))
    thread.start()
    plans = state(app_client).plans
    plans._cases["demo"] = [_Job(1, thread, threading.Event())]
    message = "Wait until writing the acceptance cases is finished"
    assert_refused(app_client, token, run_project, message)
    plans._cases.clear()
    jobs = state(app_client).creation
    job = Job(id="a" * 32, project="demo", source="existing")
    jobs._jobs[job.id] = (job, threading.Event(), thread)
    message = "Wait until creating the project is finished"
    assert_refused(app_client, token, run_project, message)
    job.state = "succeeded"


@pytest.mark.parametrize("status", ["blocked", "awaiting_approval"])
def test_a_run_that_waits_for_a_person_doesnt_refuse_it(
    app_client: TestClient, token: str, run_project: Path, status: str
) -> None:
    log = state(app_client).runs.open(run_project).run_log
    log.set_run_status(log.start_run("T07").id, RunStatus(status), "why")
    for step in ("running", status):
        apply_transition("demo", "T07", step, projects_dir=run_project.parent)
    assert delete(app_client, token).status_code == 200


# --- at the same moment ------------------------------------------------------------------


Start = Callable[[Any], object]


@pytest.mark.parametrize(
    "start",
    [
        lambda app: app.runloop.start("demo"),
        lambda app: app.runloop._continue(
            load_project("demo", projects_dir=app.settings.projects_dir), None, None, None, None
        ),
        lambda app: app.runloop.reject("demo", "T07", "note"),
        lambda app: app.runloop.discard("demo", "T07"),
        lambda app: app.plans.start("demo"),
        lambda app: app.drafts.start("demo", "more"),
        lambda app: app.plans._start_cases("demo", app.settings.projects_dir / "demo", ("T07",)),
    ],
)
def test_nothing_starts_once_the_deletion_has_begun(
    app_client: TestClient, run_project: Path, start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spoolhq.services.runloop import planning

    monkeypatch.setattr(planning, "cases_to_write", lambda *args, **kwargs: ["T07"])
    (run_project / "CONTEXT.md").write_text("# Objective\nMore.\n", encoding="utf-8")
    app = state(app_client)
    assert app.runs.hold("demo")
    assert not app.runs.hold("demo")  # and no second deletion
    with pytest.raises(RunLoopError, match="is being deleted"):
        start(app)
    assert app.runs.get("demo").run_log.list_runs() == []
    app.runs.release("demo")


def test_a_run_that_was_about_to_start_finds_nothing_and_brings_nothing_back(
    app_client: TestClient, token: str, run_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = []

    def check(*args: object) -> None:  # start() has read the project, and isn't recorded yet
        monkeypatch.undo()
        answers.append(delete(app_client, token).status_code)

    monkeypatch.setattr(roles, "check", check)
    refused = app_client.post(f"{URL}/run/next", headers=auth(token))
    assert (answers, refused.status_code) == ([200], 404)
    assert not run_project.exists()
    assert not state(app_client).runloop.active("demo")


def test_a_run_whose_project_goes_before_its_run_log_is_opened_is_refused(
    app_client: TestClient, token: str, run_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs, answers = state(app_client).runs, []

    def open_late(workspace: Path) -> Any:
        monkeypatch.undo()
        answers.append(delete(app_client, token).status_code)
        return runs.open(workspace)

    monkeypatch.setattr(runs, "open", open_late)
    refused = app_client.post(f"{URL}/run/next", headers=auth(token))
    assert (answers, refused.status_code) == ([200], 409)
    assert "run log" in refused.json()["error"]["message"]
    assert not run_project.exists()


def test_a_run_and_a_deletion_at_once_never_both_win(
    app_client: TestClient, token: str, run_project: Path
) -> None:
    barrier, codes = threading.Barrier(2), {}

    def send(path: str) -> None:
        barrier.wait()
        codes[path] = app_client.post(f"{URL}/{path}", json={}, headers=auth(token)).status_code

    threads = [threading.Thread(target=send, args=(path,)) for path in ("run/next", "delete")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert (codes["run/next"] == 201) != (codes["delete"] == 200), codes
    assert run_project.exists() == (codes["run/next"] == 201)


def test_a_project_of_that_name_isnt_created_meanwhile(
    client: TestClient, token: str, tmp_path: Path
) -> None:
    state(client).runs.hold("demo")
    body = {"name": "demo", "source": "empty", "repo_path": str(tmp_path / "new")}
    answer = client.post("/api/projects", json=body, headers=auth(token))
    assert (answer.status_code, answer.json()["error"]["field"]) == (422, "name")
    state(client).runs.release("demo")


# --- the rest of the daemon ----------------------------------------------------------------


def test_an_open_event_stream_ends_with_4404(
    client: TestClient, token: str, workspace: Path
) -> None:
    with connect(client, token) as ws:
        assert delete(client, token).status_code == 200
        assert close_code(ws) == 4404


def test_the_list_shows_the_others_while_one_goes(
    client: TestClient, token: str, workspace: Path, git_repo: Path
) -> None:
    init_project("second", git_repo, projects_dir=workspace.parent)
    runs = state(client).runs
    runs.hold("demo")
    runs.drop("demo")  # its folder is still there
    names = [p["name"] for p in client.get("/api/projects", headers=auth(token)).json()]
    assert names == ["second"]
    assert client.get(URL, headers=auth(token)).status_code == 404
    runs.release("demo")


@pytest.mark.parametrize("broken", ["project.yaml", ".spoolhq/state.db"])
def test_a_broken_project_goes_without_its_repository(
    token: str, workspace: Path, git_repo: Path, broken: str
) -> None:
    path = workspace / broken
    path.parent.mkdir(exist_ok=True)
    path.write_text("repo: [ not a database" * 50, encoding="utf-8")
    settings = load_settings()
    app = create_app(settings, token=token)
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        assert client.get(f"{URL}/deletion", headers=auth(token)).json()["repo_problem"]
        refused = delete(client, token, delete_repo=True, confirm_name="demo")
        assert refused.json()["error"]["field"] == "delete_repo"
        assert workspace.exists()
        assert delete(client, token).json()["left"] == []
        assert not workspace.exists()
    assert run_git(git_repo, "status", "--porcelain") == ""


def test_the_next_start_finishes_a_deletion(
    token: str, projects_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    hidden = projects_dir / ".demo.0123abcd.deleted"
    (hidden / "tickets").mkdir(parents=True)
    settings = load_settings()
    with (
        caplog.at_level(logging.WARNING),
        TestClient(
            create_app(settings, token=token), base_url=f"http://127.0.0.1:{settings.port}"
        ) as client,
    ):
        assert client.get("/api/projects", headers=auth(token)).json() == []
    assert not hidden.exists()
    assert "finished deleting a project" in caplog.text

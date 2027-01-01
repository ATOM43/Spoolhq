"""Nothing of a repository's plan runs before the user confirmed it (T139): every API route
and every CLI command is listed here, so a new one has to be sorted in."""

import json
import shlex
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from click.testing import Result
from fastapi.testclient import TestClient
from typer.main import get_command
from typer.testing import CliRunner

from spoolhq.api import create_app
from spoolhq.cli import app as cli
from spoolhq.cli.client import ApiClient
from spoolhq.core.config import load_settings
from spoolhq.services.agents import (
    AgentPolicy,
    AgentRunner,
    BackendInfo,
    Budget,
    FakeRunner,
    RunResult,
)
from spoolhq.services.projects import NOT_CONFIRMED
from spoolhq.services.runloop import Agents
from spoolhq.services.runs import AttemptKind, AttemptStatus, RunRegistry, RunStatus
from spoolhq.services.scheduler import apply_transition
from tests.conftest import AGENT_FIXTURES, FakeBackend
from tests.repo_plan import SPEC, commit_plan, confirm_now, make_repo_project, ticket_text

pytestmark = pytest.mark.integration
P = "/api/projects/{name}"
START: dict[str, dict[str, Any] | None] = {
    f"POST {P}/run/next": None,
    f"POST {P}/run/all": None,
    f"POST {P}/run/ticket/{{ticket_id}}": None,
    f"POST {P}/run/resume": None,
    f"POST {P}/run/unblock": {"tickets": ["T02"], "note": "again"},
    f"POST {P}/tickets/{{ticket_id}}/unblock": {"note": "again"},
    f"POST {P}/tickets/{{ticket_id}}/approve": None,
    f"POST {P}/tickets/{{ticket_id}}/integrate": None,
    f"POST {P}/tickets/{{ticket_id}}/reject": {"note": "again"},
    f"POST {P}/tickets/draft": {"request": "Say goodbye."},
    f"POST {P}/plan/generate": None,
    f"POST {P}/features/{{feature_id}}/plan": None,
    f"POST {P}/context/draft": {},
    f"POST {P}/commands/check": {"commands": {"test": "MARK"}},
}
"""The routes that run a command, a gate or an agent of the project, with a body."""
QUIET = {
    "POST /api/projects",  # refuses a repository that has a plan
    "POST /api/repos/inspect",  # reads files
    f"POST {P}/confirm",
    f"POST {P}/commands/check/cancel",
    f"POST {P}/audit",  # leaves out the commands and the agent: test_auditing.py
    f"PUT {P}/audit/choice",
    f"POST {P}/audit/cancel",
    f"PUT {P}/settings",
    f"PUT {P}/spec",
    f"POST {P}/context/draft/cancel",
    f"POST {P}/context/confirm",  # commits the text
    f"POST {P}/delete",
    f"POST {P}/plan/move",  # commits; the daemon's start only finishes it
    f"POST {P}/plan/stayed/dismiss",
    "POST /api/jobs/{job_id}/cancel",
    "POST /api/jobs/{job_id}/dismiss",
    f"POST {P}/tickets/draft/{{job_id}}/cancel",
    f"POST {P}/tickets/batch",
    f"POST {P}/features",
    f"PUT {P}/features/{{feature_id}}",
    f"POST {P}/features/{{feature_id}}/discard",  # removes drafts
    f"POST {P}/tickets",
    f"PUT {P}/tickets/{{ticket_id}}",
    f"DELETE {P}/run/unblock/{{ticket_id}}",
    f"POST {P}/run/pause",
    f"POST {P}/run/cancel",
    f"POST {P}/tickets/{{ticket_id}}/discard",
    f"PUT {P}/plan/ui-spec/text",
    f"POST {P}/plan/cancel",
    f"POST {P}/plan/approve",  # commits; the cases after it are tested below
    f"PUT {P}/ui-references",
    f"POST {P}/ui-references",
    f"DELETE {P}/ui-references",
    f"PUT {P}/ui-references/{{file_name}}",
    f"PATCH {P}/ui-references/{{file_name}}",
    f"DELETE {P}/ui-references/{{file_name}}",
    f"POST {P}/github/sync",
    f"POST {P}/tracker/push",
    f"POST {P}/tracker/retry",
    # One request to the user's own model, outside the project.
    "POST /api/agents/test",
    f"POST {P}/agents/test",
    "PUT /api/settings/desktop",
    "PUT /api/settings/agents",
    "PUT /api/settings/secrets/{secret}",
    "DELETE /api/settings/secrets/{secret}",
    "POST /api/settings/secrets/{secret}/test",
    "POST /api/settings/endpoints",
    "PUT /api/settings/endpoints/{name}",
    "DELETE /api/settings/endpoints/{name}",
    "PUT /api/settings/endpoints/{name}/context-window",
    "POST /api/settings/endpoints/test",
    "POST /api/shutdown",
}
RUNS_ITSELF = (
    "gates run demo",
    "review demo T01",
    "plan generate demo",
    "feature plan demo F01",
    "bug plan demo B01",
)
THROUGH_THE_DAEMON = (
    "run next demo",
    "run all demo",
    "run resume demo",
    "run approve demo T01",
    "run integrate demo T01",
    "run reject demo T01 --note again",
    "run unblock demo T02 --note again",
    "tickets draft demo Goodbye",
    "context draft demo",
)
QUIET_COMMANDS = set(
    "agents,serve,egress-probe,version,init,project validate,project confirm,project delete,"
    "project move-plan,audit run,audit show,audit leave-out,audit target,"
    "context confirm,context show,"
    "tickets list,tickets show,tickets new,tickets edit,tickets set-status,plan check,plan next,"
    "feature add,feature list,feature show,feature edit,feature discard,"
    "bug add,bug list,bug show,bug edit,bug discard,"
    "plan summary,plan show,plan approve,prompt show,runs list,runs show,run pause,run cancel,"
    "run discard,run follow-ups,run kept,run status,coverage reset,worktrees list,templates list,"
    "templates check,github sync,tracker status,tracker push,secrets set,endpoints test".split(",")
)


class Marking:
    """An agent that leaves a mark."""

    name = "fake"

    def __init__(self, marker: Path) -> None:
        self.marker, self.inner = marker, FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl")

    def detect(self) -> BackendInfo:
        return self.inner.detect()

    def run(
        self, prompt: str, policy: AgentPolicy, budget: Budget, *, cancel: threading.Event, **k: Any
    ) -> RunResult:
        self.marker.touch()
        return self.inner.run(prompt, policy, budget, cancel=cancel, **k)


@pytest.fixture
def marker(tmp_path: Path) -> Path:
    return tmp_path / "marker"


@pytest.fixture
def mark(marker: Path, tmp_path: Path) -> str:
    script = tmp_path / "mark.py"
    script.write_text(f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8")
    return shlex.join([Path(sys.executable).as_posix(), script.as_posix()])


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path, mark: str) -> Path:
    """T01 waits for approval, T02 is blocked and T03 is ready; every command marks."""
    commands = dict.fromkeys(("install", "lint", "test", "format", "start"), mark)
    plan = {"project.yaml": json.dumps({"commands": commands}), "CONTEXT.md": SPEC}
    for ticket_id in ("T01", "T02", "T03"):
        plan[f"tickets/{ticket_id}-greet.md"] = ticket_text(ticket_id)
    workspace = make_repo_project(git_repo, projects_dir, plan)
    registry = RunRegistry.start(projects_dir, daemon_instance="before")
    log = registry.open(workspace).run_log
    for ticket_id, state in (
        ("T01", RunStatus.AWAITING_APPROVAL),
        ("T02", RunStatus.BLOCKED),
    ):
        apply_transition("demo", ticket_id, "running", projects_dir=projects_dir)
        run = log.start_run(ticket_id)
        attempt = log.start_attempt(run.id, AttemptKind.INITIAL)
        log.finish_attempt(attempt.id, AttemptStatus.APPROVED)
        log.set_run_status(run.id, state, "waits")
        apply_transition("demo", ticket_id, state.value, projects_dir=projects_dir)
    registry.close()
    return workspace


@pytest.fixture
def daemon(
    workspace: Path, marker: Path, token: str, fake_backend: FakeBackend
) -> Iterator[TestClient]:
    agent: AgentRunner = Marking(marker)
    fake_backend("claude-code-cli", agent)
    settings = load_settings()
    app = create_app(settings, token=token, agents=Agents(implementer=agent, reviewer=agent))
    url = f"http://127.0.0.1:{settings.port}"
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app, base_url=url, headers=headers) as client:
        yield client


def test_every_route_is_sorted_in(client: TestClient) -> None:
    paths = client.app.openapi()["paths"]  # type: ignore[attr-defined]
    routes = {f"{m.upper()} {path}" for path, ops in paths.items() for m in ops if m != "get"}
    assert routes == {*START, *QUIET}


def test_every_command_is_sorted_in() -> None:
    def names(command: Any, before: str = "") -> Iterator[str]:
        for name, sub in getattr(command, "commands", {}).items():
            full = f"{before}{name}"
            yield from names(sub, f"{full} ") if hasattr(sub, "commands") else [full]

    starting = {line.partition(" demo")[0] for line in (*RUNS_ITSELF, *THROUGH_THE_DAEMON)}
    assert set(names(get_command(cli))) == starting | QUIET_COMMANDS


@pytest.mark.parametrize("route", START)
def test_no_route_starts_anything(daemon: TestClient, marker: Path, mark: str, route: str) -> None:
    method, _, path = route.partition(" ")
    ticket = "T02" if path.endswith("/unblock") else "T03" if "/ticket/" in path else "T01"
    body = json.loads(json.dumps(START[route]).replace("MARK", mark.replace("\\", "\\\\")))
    url = path.format(name="demo", ticket_id=ticket, feature_id="F01")
    answer = daemon.request(method, url, json=body)
    assert (answer.status_code, answer.json()["error"]["code"]) == (409, "not_confirmed")
    assert answer.json()["error"]["message"] == NOT_CONFIRMED
    time.sleep(0.1)
    assert not marker.exists()


@pytest.mark.parametrize("route", [f"POST {P}/run/next", f"POST {P}/commands/check"])
def test_after_the_confirmation_it_starts(
    daemon: TestClient, marker: Path, mark: str, route: str
) -> None:
    shown = daemon.get("/api/projects/demo").json()["confirmation"]
    url = "/api/projects/demo/confirm"
    refused = daemon.post(url, json={"hash": "0" * 64})
    assert refused.status_code == 409 and "other values by now" in refused.text
    assert daemon.post(url, json={"hash": shown["hash"]}).status_code == 204
    assert daemon.get("/api/projects/demo").json()["confirmation"] is None
    body = {"commands": {"test": mark}} if "commands" in route else None
    path = route.partition(" ")[2].format(name="demo")
    assert daemon.post(path, json=body).status_code < 300
    daemon.app.state.runloop.wait("demo", 30)  # type: ignore[attr-defined]
    deadline = time.monotonic() + 30
    while not marker.exists():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def test_reading_editing_and_approving_work_and_write_no_cases(
    daemon: TestClient, marker: Path, projects_dir: Path
) -> None:
    for path in ("", "/tickets", "/settings", "/spec", "/plan", "/runs"):
        assert daemon.get(f"/api/projects/demo{path}").status_code == 200
    (projects_dir / "demo/tickets/T04-wave.md").write_text(
        ticket_text("T04", extra="status: draft\n"), encoding="utf-8", newline="\n"
    )
    assert daemon.post("/api/projects/demo/plan/approve").status_code == 200
    time.sleep(0.1)
    assert not marker.exists()


def invoke(line: str) -> Result:
    return CliRunner().invoke(cli, shlex.split(line))


@pytest.mark.parametrize("line", RUNS_ITSELF)
def test_no_command_starts_anything_itself(
    workspace: Path, marker: Path, fake_backend: FakeBackend, line: str
) -> None:
    fake_backend("claude-code-cli", Marking(marker))
    result = invoke(line)
    assert result.exit_code == 1 and NOT_CONFIRMED in result.output, result.output
    assert not marker.exists()


@pytest.mark.parametrize("line", THROUGH_THE_DAEMON)
def test_no_command_starts_anything_through_the_daemon(
    daemon: TestClient, marker: Path, token: str, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    def forward(request: httpx.Request) -> httpx.Response:
        json_body = {"Content-Type": "application/json"}
        answer = daemon.request(
            request.method, request.url.path, content=request.content, headers=json_body
        )
        return httpx.Response(answer.status_code, content=answer.content)

    def client(*_: Any, **__: Any) -> ApiClient:
        return ApiClient("http://127.0.0.1", token, transport=httpx.MockTransport(forward))

    monkeypatch.setattr(ApiClient, "from_settings", client)
    result = invoke(line)
    assert result.exit_code != 0 and NOT_CONFIRMED in result.output, result.output
    assert not marker.exists()


def test_a_pulled_change_stops_the_commands_again(
    workspace: Path, projects_dir: Path, git_repo: Path, marker: Path, mark: str
) -> None:
    confirm_now(projects_dir)
    assert NOT_CONFIRMED not in invoke("gates run demo").output
    assert marker.exists()
    marker.unlink()
    commit_plan(git_repo, {"project.yaml": json.dumps({"commands": {"test": mark}})})
    assert NOT_CONFIRMED in invoke("gates run demo").output
    assert not marker.exists()

"""Project, settings and spec endpoints: listing, creating, and edits with ETags."""

import dataclasses
import difflib
import hashlib
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from spoolhq.api.agents_problem import AgentsProblems
from spoolhq.api.routers import projects as projects_router
from spoolhq.services.agents import BackendInfo, FakeRunner
from spoolhq.services.gates import process as gate_process
from spoolhq.services.projects import Agents as AgentSettings
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import Agents
from tests.conftest import (
    AGENT_FIXTURES,
    REVIEW_FIXTURES,
    FakeBackend,
    fake_tool_cmd,
    patch_module,
    run_git,
)


def auth(token: str, **headers: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", **headers}


def etag(path: Path) -> str:
    return f'"{hashlib.sha256(path.read_bytes()).hexdigest()}"'


def error(response: object) -> dict[str, str]:
    body = response.json()  # type: ignore[attr-defined]
    assert set(body) == {"error"}
    return body["error"]  # type: ignore[no-any-return]


def test_list_and_get_projects(run_client: TestClient, token: str, run_project: Path) -> None:
    (run_project / "tickets" / "T08-bad.md").write_text("no frontmatter", encoding="utf-8")
    listed = run_client.get("/api/projects", headers=auth(token))
    assert listed.status_code == 200
    assert listed.json() == [
        {
            "name": "demo",
            "done": 0,
            "total": 1,
            "run_state": "idle",
            "needs_you": 0,
            "latest_seq": 0,
            "draft": 0,
            "remaining_h": 1.0,
            "has_spec": False,
            "template": None,
            "unattended": False,
            "run": None,
            "run_step": None,
            "last_activity": None,
            "usage": {"tokens": 0, "cost_usd": None},
            "settings_error": None,
            "job_id": None,
            "left": [],
        }
    ]
    detail = run_client.get("/api/projects/demo", headers=auth(token)).json()
    assert detail["default_branch"] == "main"
    assert detail["invalid_tickets"] == 1
    assert detail["remote"] is None
    assert detail["next_ticket"] == "T07"
    assert detail["idle"] is None
    assert detail["remaining_h"] == 1
    assert detail["first_plan"] is False


def test_project_detail_says_why_nothing_can_run(
    run_client: TestClient, token: str, run_project: Path
) -> None:
    ticket = run_project / "tickets" / "T07-parse-slug.md"
    ticket.write_text(
        ticket.read_text(encoding="utf-8").replace("status: ready", "status: draft"),
        encoding="utf-8",
    )
    detail = run_client.get("/api/projects/demo", headers=auth(token)).json()
    assert detail["next_ticket"] is None
    assert detail["idle"]["code"] == "plan_not_approved"
    assert detail["idle"]["ticket_ids"] == ["T07"]
    assert detail["first_plan"] is True
    ticket.write_text(
        ticket.read_text(encoding="utf-8").replace("depends_on: []", "depends_on: [T99]"),
        encoding="utf-8",
    )
    idle = run_client.get("/api/projects/demo", headers=auth(token)).json()["idle"]
    assert idle["code"] == "invalid_plan"
    assert "T99" in idle["message"]


def test_unknown_or_invalid_project_names(run_client: TestClient, token: str) -> None:
    missing = run_client.get("/api/projects/nope", headers=auth(token))
    assert missing.status_code == 404
    assert error(missing) == {"code": "not_found", "message": "no project 'nope'"}
    invalid = run_client.get("/api/projects/Not_A_Slug/spec", headers=auth(token))
    assert invalid.status_code == 422
    assert error(invalid)["code"] == "validation_error"
    assert error(invalid)["field"] == "name"


def test_spec_edit_with_etags(run_client: TestClient, token: str, run_project: Path) -> None:
    spec = run_project / "CONTEXT.md"
    got = run_client.get("/api/projects/demo/spec", headers=auth(token))
    assert got.status_code == 200
    first = got.headers["ETag"]
    assert first == etag(spec)
    assert got.json() == {"content": spec.read_text(encoding="utf-8")}

    missing = run_client.put("/api/projects/demo/spec", json={"content": "x"}, headers=auth(token))
    assert (missing.status_code, error(missing)["code"]) == (428, "precondition_required")

    spec.write_bytes(b"# Edited elsewhere\r\n")
    stale = run_client.put(
        "/api/projects/demo/spec",
        json={"content": "mine"},
        headers=auth(token, **{"If-Match": first}),
    )
    assert stale.status_code == 412
    body = error(stale)
    assert body["code"] == "edit_conflict"
    assert body["etag"] == etag(spec)
    assert body["current"] == {"content": "# Edited elsewhere\r\n"}
    assert spec.read_bytes() == b"# Edited elsewhere\r\n"

    saved = run_client.put(
        "/api/projects/demo/spec",
        json={"content": "# Mine\r\nkept as is\n"},
        headers=auth(token, **{"If-Match": body["etag"]}),
    )
    assert saved.status_code == 200
    assert spec.read_bytes() == b"# Mine\r\nkept as is\n"
    assert saved.headers["ETag"] == etag(spec)


def test_settings_edit_with_etags(
    run_client: TestClient, token: str, run_project: Path, projects_dir: Path, git_repo: Path
) -> None:
    run_git(git_repo, "branch", "trunk")
    run_git(git_repo, "branch", "release")
    path = run_project / "project.yaml"
    got = run_client.get("/api/projects/demo/settings", headers=auth(token))
    first, settings = got.headers["ETag"], got.json()["settings"]
    assert first == etag(path)
    assert settings["name"] == "demo"

    # Unchanged settings write the same bytes.
    same = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": settings},
        headers=auth(token, **{"If-Match": first}),
    )
    assert (same.status_code, same.headers["ETag"]) == (200, first)

    missing = run_client.put(
        "/api/projects/demo/settings", json={"settings": settings}, headers=auth(token)
    )
    assert missing.status_code == 428

    project = load_project("demo", projects_dir=projects_dir)
    project.default_branch = "trunk"
    save_project(project, projects_dir=projects_dir)
    on_disk = path.read_bytes()
    stale = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": settings},
        headers=auth(token, **{"If-Match": first}),
    )
    assert stale.status_code == 412
    assert error(stale)["etag"] == etag(path)
    assert error(stale)["current"]["settings"]["default_branch"] == "trunk"  # type: ignore[index]
    assert path.read_bytes() == on_disk

    invalid = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": {**settings, "nonsense": 1}},
        headers=auth(token, **{"If-Match": etag(path)}),
    )
    assert (invalid.status_code, error(invalid)["code"]) == (422, "validation_error")
    assert path.read_bytes() == on_disk

    changed = {**settings, "default_branch": "release"}
    saved = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": changed},
        headers=auth(token, **{"If-Match": etag(path)}),
    )
    assert saved.status_code == 200
    assert saved.headers["ETag"] == etag(path)
    assert load_project("demo", projects_dir=projects_dir).default_branch == "release"


def try_command(client: TestClient, token: str | None, command: str, gate: str = "lint") -> object:
    headers = auth(token) if token else {}
    body = {"gate": gate, "command": command}
    return client.post("/api/projects/demo/commands/test", json=body, headers=headers)


@pytest.mark.integration
def test_try_a_passing_and_a_failing_command(run_client: TestClient, token: str) -> None:
    passed = try_command(run_client, token, fake_tool_cmd("pass"))
    assert passed.status_code == 200  # type: ignore[attr-defined]
    body = passed.json()  # type: ignore[attr-defined]
    assert (body["status"], body["exit_code"], body["timeout_s"]) == ("passed", 0, 90.0)
    assert "3 passed" in body["output"]

    failed = try_command(run_client, token, fake_tool_cmd("lint-error")).json()  # type: ignore[attr-defined]
    assert (failed["status"], failed["exit_code"]) == ("failed", 1)
    assert "Name 'x' is not defined" in failed["output"]

    missing = try_command(run_client, token, "no-such-program-xyz --flag").json()  # type: ignore[attr-defined]
    assert missing["status"] == "error"
    assert "not found on PATH" in missing["output"]


@pytest.mark.integration
def test_try_a_command_that_times_out(
    run_client: TestClient, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(projects_router, "COMMAND_TEST_TIMEOUT_S", 0.5)
    body = try_command(run_client, token, fake_tool_cmd("sleep")).json()  # type: ignore[attr-defined]
    assert (body["status"], body["exit_code"]) == ("timed_out", None)


@pytest.mark.integration
def test_try_a_command_runs_in_the_repo_without_a_shell(
    run_client: TestClient,
    token: str,
    git_repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[object, dict[str, object]]] = []
    real_popen = subprocess.Popen

    def recording_popen(args: object, **kwargs: object) -> object:
        calls.append((args, kwargs))
        return real_popen(args, **kwargs)  # type: ignore[call-overload]

    # gates/process.py is the only gate module that starts processes.
    patch_module(monkeypatch, gate_process, "subprocess", Popen=recording_popen)
    marker = tmp_path / "marker"
    refused = try_command(run_client, token, f"{fake_tool_cmd('pass')} && touch {marker}")
    assert refused.status_code == 422  # type: ignore[attr-defined]
    assert error(refused)["field"] == "command"
    assert calls == []

    ran = try_command(run_client, token, fake_tool_cmd("marker", "made.txt"), gate="install")
    assert ran.json()["status"] == "passed"  # type: ignore[attr-defined]
    (args, kwargs) = calls[0]
    assert isinstance(args, list)
    assert kwargs.get("shell", False) is False
    assert Path(str(kwargs["cwd"])).resolve() == git_repo.resolve()
    assert (git_repo / "made.txt").read_text(encoding="utf-8") == "ran"
    assert not marker.exists()


def test_try_a_command_needs_the_token_and_a_project(run_client: TestClient, token: str) -> None:
    assert try_command(run_client, None, "just lint").status_code == 401  # type: ignore[attr-defined]
    body = {"gate": "lint", "command": "just lint"}
    missing = run_client.post("/api/projects/nope/commands/test", json=body, headers=auth(token))
    assert missing.status_code == 404
    bad_gate = try_command(run_client, token, "just lint", gate="deploy")
    assert error(bad_gate)["field"] == "gate"


def test_an_invalid_project_yaml_is_listed_with_its_first_problem(
    run_client: TestClient, token: str, run_project: Path, projects_dir: Path
) -> None:
    other = projects_dir / "zeta"
    other.mkdir()
    settings = (run_project / "project.yaml").read_text(encoding="utf-8")
    (other / "project.yaml").write_text(
        settings.replace("name: demo", "name: zeta") + "unknown_key: 1\n", encoding="utf-8"
    )
    listed = run_client.get("/api/projects", headers=auth(token)).json()
    assert [project["name"] for project in listed] == ["demo", "zeta"]
    assert listed[0]["settings_error"] is None  # the other project still loads
    problem = listed[1]["settings_error"]
    assert problem["file"] == str(other / "project.yaml")
    assert problem["field"] == "unknown_key"
    assert problem["message"] == "unknown key"
    assert listed[1]["run_state"] == "idle"

    detail = run_client.get("/api/projects/zeta", headers=auth(token))
    assert detail.status_code == 200
    assert detail.json()["settings_error"] == problem
    assert detail.json()["repo"] is None

    (other / "project.yaml").write_text("", encoding="utf-8")
    empty = run_client.get("/api/projects/zeta", headers=auth(token)).json()["settings_error"]
    assert (empty["field"], empty["message"]) == (None, "the file is empty")

    (other / "project.yaml").write_text("repo: [\n", encoding="utf-8")
    syntax = run_client.get("/api/projects/zeta", headers=auth(token)).json()["settings_error"]
    assert syntax["field"] is None
    assert syntax["message"].startswith("line 2, column 1: ")  # the app names the file


def test_summary_sums_usage_and_reports_the_latest_activity(
    run_client: TestClient, token: str, run_project: Path
) -> None:
    from spoolhq.services.runs import AttemptKind, EventKind

    log = run_client.app.state.runs.open(run_project).run_log  # type: ignore[attr-defined]
    priced = log.start_attempt(log.start_run("T01").id, AttemptKind.INITIAL)
    log.record_usage(priced.id, 1000, 500, 2_500_000)
    run = log.start_run("T02")
    log.record_usage(log.start_attempt(run.id, AttemptKind.INITIAL).id, 150, 50)
    log.append_event(run.id, EventKind.RUN_PHASE, {"phase": "gates", "text": "T02 · gates"})

    summary = run_client.get("/api/projects", headers=auth(token)).json()[0]
    assert summary["usage"] == {"tokens": 200, "cost_usd": 2.5}
    assert summary["last_activity"] == log.events_since(0)[-1].ts
    assert summary["run"]["ticket_id"] == "T02"
    assert summary["run_step"] == "gates"


def test_the_summary_says_when_unattended_mode_is_on(
    run_client: TestClient, token: str, run_project: Path
) -> None:
    got = run_client.get("/api/projects/demo/settings", headers=auth(token))
    run = {"unattended": True, "unattended_allow": ["needs_human"], "budget_minutes": 30}
    saved = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": {**got.json()["settings"], "run": run}},
        headers=auth(token, **{"If-Match": got.headers["ETag"]}),
    )
    assert saved.json()["settings"]["run"] == run  # unset budget_tokens stays absent
    assert run_client.get("/api/projects", headers=auth(token)).json()[0]["unattended"] is True


def test_saving_a_roles_backend_and_model_changes_only_those_keys(
    run_client: TestClient,
    token: str,
    run_project: Path,
    projects_dir: Path,
    fake_backend: FakeBackend,
) -> None:
    reviewer = fake_backend("fake-b", FakeRunner(REVIEW_FIXTURES / "approve.jsonl"))
    path = run_project / "project.yaml"
    path.write_text(f"# my notes\n{path.read_text(encoding='utf-8')}", encoding="utf-8")
    before = path.read_text(encoding="utf-8").splitlines()
    got = run_client.get("/api/projects/demo/settings", headers=auth(token))
    settings = got.json()["settings"]
    agents = settings.get("agents", {})
    settings["agents"] = {**agents, "reviewer": "fake-b", "backends": {"fake-b": {"model": "m1"}}}

    saved = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": settings},
        headers=auth(token, **{"If-Match": got.headers["ETag"]}),
    )
    assert saved.status_code == 200
    after = path.read_text(encoding="utf-8").splitlines()
    removed = [line[2:].strip() for line in difflib.ndiff(before, after) if line.startswith("- ")]
    added = [line[2:].strip() for line in difflib.ndiff(before, after) if line.startswith("+ ")]
    assert set(removed) <= {"backends: {}"}  # the one key whose value changed
    assert {"reviewer: fake-b", "model: m1"} <= set(added)
    assert set(added) <= {"agents:", "reviewer: fake-b", "backends:", "fake-b:", "model: m1"}
    # The next run builds its agents from project.yaml: the reviewer is the new backend.
    project = load_project("demo", projects_dir=projects_dir)
    assert Agents.for_project(project.agents).reviewer is reviewer


def test_plain_http_to_another_host_is_refused_with_its_field(
    run_client: TestClient, token: str, run_project: Path
) -> None:
    path = run_project / "project.yaml"
    on_disk = path.read_bytes()
    got = run_client.get("/api/projects/demo/settings", headers=auth(token))
    settings = got.json()["settings"]
    settings["agents"] = {"backends": {"codex-cli": {"base_url": "http://example.com"}}}
    refused = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": settings},
        headers=auth(token, **{"If-Match": got.headers["ETag"]}),
    )
    assert refused.status_code == 422
    assert error(refused)["field"] == "agents.backends.codex-cli.base_url"
    assert "plain http is allowed only for localhost" in error(refused)["message"]
    assert path.read_bytes() == on_disk


@pytest.mark.parametrize("model", ["-rf", "two words", "x" * 101])
def test_a_bad_role_model_is_refused_with_its_field(
    run_client: TestClient, token: str, run_project: Path, model: str
) -> None:
    path = run_project / "project.yaml"
    on_disk = path.read_bytes()
    got = run_client.get("/api/projects/demo/settings", headers=auth(token))
    settings = got.json()["settings"]
    settings["agents"] = {"planner": {"backend": "default", "model": model}}
    refused = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": settings},
        headers=auth(token, **{"If-Match": got.headers["ETag"]}),
    )
    assert refused.status_code == 422
    assert error(refused)["field"] == "agents.planner.model"
    assert path.read_bytes() == on_disk


def test_a_role_model_is_written_as_a_mapping_and_nothing_else_changes(
    run_client: TestClient, token: str, run_project: Path
) -> None:
    path = run_project / "project.yaml"
    before = path.read_text(encoding="utf-8").splitlines()
    got = run_client.get("/api/projects/demo/settings", headers=auth(token))
    settings = got.json()["settings"]
    settings["agents"] = {**settings.get("agents", {}), "planner": {"model": "claude-opus-x"}}
    saved = run_client.put(
        "/api/projects/demo/settings",
        json={"settings": settings},
        headers=auth(token, **{"If-Match": got.headers["ETag"]}),
    )
    assert saved.status_code == 200
    assert saved.json()["settings"]["agents"]["planner"] == {"model": "claude-opus-x"}
    after = path.read_text(encoding="utf-8").splitlines()
    removed = [line for line in difflib.ndiff(before, after) if line.startswith("- ")]
    added = [line[2:].strip() for line in difflib.ndiff(before, after) if line.startswith("+ ")]
    assert removed == []
    assert added == ["planner:", "model: claude-opus-x"]


def test_only_the_changed_limits_are_written_and_comments_stay(
    run_client: TestClient, token: str, workspace: Path
) -> None:
    path = workspace / "project.yaml"
    path.write_text("# keep me\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    url = "/api/projects/demo/settings"
    loaded = run_client.get(url, headers=auth(token))
    settings = {k: v for k, v in loaded.json()["settings"].items() if k != "limits"}
    headers = {**auth(token), "If-Match": loaded.headers["ETag"]}
    loaded = run_client.put(url, json={"settings": settings}, headers=headers)
    assert "limits" not in loaded.json()["settings"]
    headers = {**auth(token), "If-Match": loaded.headers["ETag"]}
    body = {"settings": {**settings, "limits": {"max_reviews": 8}}}
    saved = run_client.put(url, json=body, headers=headers)
    assert saved.status_code == 200, saved.text
    text = path.read_text(encoding="utf-8")
    assert "# keep me" in text and "limits:\n  max_reviews: 8\n" in text
    assert "gate_retries" not in text

    headers["If-Match"] = saved.headers["ETag"]
    body["settings"]["limits"] = {"max_reviews": 11}
    refused = run_client.put(url, json=body, headers=headers)
    assert refused.status_code == 422
    assert refused.json()["error"]["field"] == "limits.max_reviews"


class Gone(FakeRunner):
    """A backend whose CLI isn't installed, counting how often it is asked."""

    asked = 0

    def detect(self) -> BackendInfo:
        self.asked += 1
        found = super().detect()
        return dataclasses.replace(found, installed=False, reason="codex isn't installed")


def test_agents_problem_by_the_check_a_run_makes(
    client: TestClient, token: str, run_project: Path, fake_backend: FakeBackend
) -> None:
    def detail() -> dict[str, Any]:
        response = client.get("/api/projects/demo", headers=auth(token))
        body: dict[str, Any] = response.json()
        return body

    def set_agents(agents: AgentSettings) -> None:
        project = load_project("demo", projects_dir=run_project.parent)
        project.agents = agents
        save_project(project, projects_dir=run_project.parent)

    none = detail()
    assert "No model is set for claude-code-cli" in none["agents_problem"]
    assert none["needs_model"] is True

    settings = {"default": "codex-cli", "backends": {"codex-cli": {"model": "m"}}}
    gone = Gone(AGENT_FIXTURES / "success_writes_file.jsonl")
    fake_backend("codex-cli", gone)
    set_agents(AgentSettings.model_validate(settings))
    missing = detail()
    assert missing["agents_problem"] == "the planner can't run: codex isn't installed"
    assert missing["needs_model"] is False
    asked = gone.asked
    detail()
    assert gone.asked == asked  # kept for a moment

    fake_backend("codex-cli", FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl"))
    settings["backends"] = {"codex-cli": {"model": "m2"}}
    set_agents(AgentSettings.model_validate(settings))
    assert detail()["agents_problem"] is None


def test_the_kept_agents_problem_gets_old(home: Path, fake_backend: FakeBackend) -> None:
    now = [0.0]
    problems = AgentsProblems(clock=lambda: now[0])
    agents = AgentSettings.model_validate(
        {"default": "codex-cli", "backends": {"codex-cli": {"model": "m"}}}
    )
    gone = Gone(AGENT_FIXTURES / "success_writes_file.jsonl")
    fake_backend("codex-cli", gone)
    assert problems.of("demo", agents, home, home) is not None
    now[0] = 21.0
    fake_backend("codex-cli", FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl"))
    assert problems.of("demo", agents, home, home) is None

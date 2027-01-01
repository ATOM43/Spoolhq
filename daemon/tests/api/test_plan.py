"""The plan endpoints: token, generate (202 and a ``plan`` run), approve and its refusals."""

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from spoolhq.api import create_app
from spoolhq.core.config import load_settings
from spoolhq.services.agents import FakeRunner
from spoolhq.services.runloop import Agents
from spoolhq.services.runloop.planning import _Job
from spoolhq.services.runs import RunKind, RunLog, RunStatus
from tests.conftest import (
    DASHBOARD_PLAN,
    REVIEW_FIXTURES,
    UI_SPEC,
    commit_file,
    dashboard_without_commands,
    run_git,
    stack_transcript,
)

ROUTES = [f"/api/projects/demo/plan/{action}" for action in ("generate", "cancel", "approve")]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def plan_client(plan_project: Path, token: str) -> Iterator[TestClient]:
    """The app with a planner that replays the dashboard plan."""
    settings = load_settings()
    reviewer = FakeRunner(REVIEW_FIXTURES / "approve.jsonl")
    agents = Agents(implementer=reviewer, reviewer=reviewer, planner=FakeRunner(DASHBOARD_PLAN))
    app = create_app(settings, token=token, agents=agents)
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as test_client:
        yield test_client


@pytest.mark.parametrize("path", ROUTES)
def test_every_plan_route_needs_the_token(plan_client: TestClient, path: str) -> None:
    assert plan_client.post(path).status_code == 401


def test_generate_returns_202_and_the_run_is_logged_as_a_plan(
    plan_client: TestClient, token: str, plan_project: Path
) -> None:
    response = plan_client.post("/api/projects/demo/plan/generate", headers=auth(token), json={})

    assert response.status_code == 202
    body = response.json()
    assert body["run"]["kind"] == "plan"
    assert body["run"]["status"] == "running"
    plan_client.app.state.plans.wait("demo", 30)  # type: ignore[attr-defined]

    with RunLog.open_read_only(plan_project) as run_log:
        run = run_log.get_run(body["run_id"])
        usage = run_log.run_usage(run.id)
    assert (run.kind, run.status) == (RunKind.PLAN, RunStatus.DONE)
    assert usage.weighted_tokens > 0
    assert len(list((plan_project / "tickets").iterdir())) == 18


def test_generate_without_a_body_and_with_a_template(plan_client: TestClient, token: str) -> None:
    response = plan_client.post(
        "/api/projects/demo/plan/generate", headers=auth(token), json={"template_description": "x"}
    )
    assert response.status_code == 202
    plan_client.app.state.plans.wait("demo", 30)  # type: ignore[attr-defined]
    assert (
        plan_client.post("/api/projects/demo/plan/generate", headers=auth(token)).status_code == 202
    )
    plan_client.app.state.plans.wait("demo", 30)  # type: ignore[attr-defined]


def test_generate_refusals(plan_client: TestClient, token: str, plan_project: Path) -> None:
    missing = plan_client.post("/api/projects/nope/plan/generate", headers=auth(token))
    assert (missing.status_code, missing.json()) == (
        404,
        {"error": {"code": "not_found", "message": "no project 'nope'"}},
    )
    (plan_project / "CONTEXT.md").unlink()
    response = plan_client.post("/api/projects/demo/plan/generate", headers=auth(token))
    assert response.status_code == 409
    assert response.json()["error"]["message"].startswith("no CONTEXT.md in ")


def ticket(
    tickets: Path,
    ticket_id: str,
    deps: str = "",
    *,
    status: str = "draft",
    done_when: bool = True,
    name: str = "x",
) -> Path:
    path = tickets / f"{ticket_id}-{name}.md"
    body = "\n## Done when\n\n- [ ] it works\n" if done_when else "\n## Scope\n\n- x\n"
    path.write_text(
        f"---\nid: {ticket_id}\ntitle: X\nphase: 0\ndepends_on: [{deps}]\nstatus: {status}\n"
        f"estimate_h: 2.5\n---\n{body}",
        encoding="utf-8",
    )
    return path


def get_plan(client: TestClient, token: str) -> dict[str, object]:
    response = client.get("/api/projects/demo/plan", headers=auth(token))
    assert response.status_code == 200
    body: dict[str, object] = response.json()
    return body


def test_the_plan_route_needs_the_token(plan_client: TestClient) -> None:
    assert plan_client.get("/api/projects/demo/plan").status_code == 401


def test_plan_summary_none_draft_and_approved(
    plan_client: TestClient, token: str, plan_project: Path
) -> None:
    assert get_plan(plan_client, token) == {
        "state": "none",
        "generated_at": None,
        "feature": None,
        "ticket_count": 0,
        "total_h": 0.0,
        "problems": [],
        "warnings": [],
        "stack": None,
        "ui_commit": None,
        "missing_inputs": [],
        "not_built": [],
        "understood": [],
        "run": None,
    }
    response = plan_client.post("/api/projects/demo/plan/generate", headers=auth(token))
    assert response.status_code == 202
    plan_client.app.state.plans.wait("demo", 30)  # type: ignore[attr-defined]

    draft = get_plan(plan_client, token)
    assert (draft["state"], draft["ticket_count"], draft["problems"]) == ("draft", 18, [])
    assert isinstance(draft["generated_at"], str)
    assert draft["understood"][0] == {
        "text": "A result without a demand gets no verdict.",
        "kind": "assumed",
        "parts": [
            {
                "part": "S4",
                "text": "Give each result a pass, warn or fail verdict against its demand.",
            }
        ],
    }
    assert draft["total_h"] == sum(
        float(line.split(":")[1])
        for path in (plan_project / "tickets").iterdir()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("estimate_h:")
    )

    ok = plan_client.post("/api/projects/demo/plan/approve", headers=auth(token))
    assert ok.status_code == 200
    approved = get_plan(plan_client, token)
    assert (approved["state"], approved["ticket_count"]) == ("approved", 18)
    assert approved["generated_at"] == draft["generated_at"]
    missing = plan_client.get("/api/projects/nope/plan", headers=auth(token))
    assert missing.status_code == 404


def test_the_plan_has_its_latest_run(
    plan_client: TestClient, token: str, plan_project: Path
) -> None:
    started = plan_client.post("/api/projects/demo/plan/generate", headers=auth(token)).json()
    plan_client.app.state.plans.wait("demo", 30)  # type: ignore[attr-defined]
    run = get_plan(plan_client, token)["run"]
    assert isinstance(run, dict)
    assert run["started_at"] <= run["ended_at"]
    assert {k: v for k, v in run.items() if not k.endswith("_at")} == {
        "id": started["run_id"],
        "attempt": 1,
        "status": "done",
        "reason": "18 draft tickets written",
        "feature": None,
    }


def test_cancel_stops_the_planner_and_is_409_without_one(
    plan_client: TestClient, token: str
) -> None:
    def cancel(project: str = "demo") -> tuple[int, dict[str, object]]:
        answer = plan_client.post(f"/api/projects/{project}/plan/cancel", headers=auth(token))
        return answer.status_code, answer.json()

    refused = {"error": {"code": "conflict", "message": "no plan is being generated for 'demo'"}}
    assert cancel() == (409, refused)
    assert cancel("nope")[0] == 404
    plans = plan_client.app.state.plans  # type: ignore[attr-defined]
    started = plan_client.post("/api/projects/demo/plan/generate", headers=auth(token)).json()
    plans.wait("demo", 30)
    release = threading.Event()
    worker = threading.Thread(target=release.wait, daemon=True)
    worker.start()
    job = plans._jobs["demo"] = _Job(started["run_id"], worker, threading.Event())
    status, body = cancel()
    release.set()
    worker.join()
    assert (status, body["id"], body["kind"]) == (200, started["run_id"], "plan")
    assert job.cancel.is_set()


def get_ui_spec(client: TestClient, token: str) -> dict[str, object]:
    response = client.get("/api/projects/demo/plan/ui-spec", headers=auth(token))
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


@pytest.mark.parametrize("newline", ["\n", "\r\n"])  # as an editor on Windows saves it
def test_the_ui_spec_in_parts(
    ui_project: Path, plan_client: TestClient, token: str, newline: str
) -> None:
    path = "/api/projects/{}/plan/ui-spec"
    assert plan_client.get(path.format("demo")).status_code == 401
    assert plan_client.get(path.format("nope"), headers=auth(token)).status_code == 404
    missing = plan_client.get(path.format("demo"), headers=auth(token))
    assert (missing.status_code, missing.json()) == (
        404,
        {"error": {"code": "not_found", "message": "'demo' has no UI spec yet"}},
    )

    file = ui_project / "UI.md"
    file.write_text(UI_SPEC, encoding="utf-8", newline=newline)
    assert get_ui_spec(plan_client, token) == {
        "path": str(file),
        "summary": "UI spec: 1 screen (1 new), 1 without an image, 1 assumption",
        "no_ui": None,
        "sections": [
            {"name": "Shell", "text": "status: new\n\nHeader with the app name."},
            {"name": "Assumptions", "text": "- Sorting was open: newest first."},
        ],
        "screens": [
            {
                "id": "home",
                "status": "new",
                "route": "/",
                "references": [],
                "text": "A table of parts.",
            }
        ],
        "raw": None,
        "problems": [],
    }

    file.write_text(
        UI_SPEC.replace("reference: none", "reference: gone.png"), encoding="utf-8", newline=newline
    )
    gone = get_ui_spec(plan_client, token)  # still readable in parts
    assert gone["problems"] == [
        {"line": 14, "message": "screen 'home', line 14: the reference 'gone.png' doesn't exist"}
    ]
    assert gone["raw"] is None and gone["screens"]

    file.write_text(
        "# UI spec\n\n## No UI\nA command-line tool.\n", encoding="utf-8", newline=newline
    )
    no_ui = get_ui_spec(plan_client, token)
    assert (no_ui["no_ui"], no_ui["screens"]) == ("A command-line tool.", [])

    broken = UI_SPEC.replace("status: new\nreference", "status: odd\nreference")
    file.write_text(broken, encoding="utf-8", newline=newline)
    raw = get_ui_spec(plan_client, token)
    assert (raw["raw"], raw["summary"], raw["screens"]) == (broken, None, [])
    problems = raw["problems"]
    assert isinstance(problems, list)
    assert [p["line"] for p in problems] == [13]
    assert "status must be existing, changed or new" in problems[0]["message"]


def test_no_ui_spec_when_it_is_turned_off(
    plan_client: TestClient, token: str, plan_project: Path
) -> None:
    (plan_project / "UI.md").write_text(UI_SPEC, encoding="utf-8")
    off = plan_client.get("/api/projects/demo/plan/ui-spec", headers=auth(token))
    assert off.status_code == 404
    assert off.json()["error"]["message"] == "the UI spec is turned off for 'demo'"


def test_planning_while_the_planner_runs(plan_client: TestClient, token: str) -> None:
    plans = plan_client.app.state.plans  # type: ignore[attr-defined]
    release = threading.Event()
    worker = threading.Thread(target=release.wait, daemon=True)
    worker.start()
    plans._jobs["demo"] = _Job(1, worker, threading.Event())
    try:
        assert get_plan(plan_client, token)["state"] == "planning"
    finally:
        release.set()
        worker.join()
    assert get_plan(plan_client, token)["state"] == "none"


def test_each_problem_has_its_code_and_ticket_ids(
    plan_client: TestClient, token: str, plan_project: Path
) -> None:
    tickets = plan_project / "tickets"
    tickets.mkdir(exist_ok=True)
    ticket(tickets, "T01", "T03")
    ticket(tickets, "T02", "T01")
    ticket(tickets, "T03", "T02")
    ticket(tickets, "T04", "T99")
    ticket(tickets, "T05", name="a")
    ticket(tickets, "T05", name="b")
    ticket(tickets, "T06", done_when=False)
    ticket(tickets, "T07", status="done", done_when=False)  # done: nothing left to review

    problems = get_plan(plan_client, token)["problems"]
    assert problems == [
        {
            "code": "unknown_dependency",
            "message": "T04 depends on T99, which does not exist",
            "ticket_ids": ["T04", "T99"],
        },
        {
            "code": "cycle",
            "message": "cycle: T01 → T02 → T03 → T01",
            "ticket_ids": ["T01", "T02", "T03"],
        },
        {
            "code": "duplicate_id",
            "message": "T05 is defined in T05-a.md and T05-b.md",
            "ticket_ids": ["T05"],
        },
        {"code": "missing_done_when", "message": "T06 has no 'Done when'", "ticket_ids": ["T06"]},
    ]


def test_an_invalid_ticket_file_is_a_problem(
    plan_client: TestClient, token: str, plan_project: Path
) -> None:
    tickets = plan_project / "tickets"
    tickets.mkdir(exist_ok=True)
    ticket(tickets, "T01")
    (tickets / "T02-x.md").write_text("---\nid: T02\n---\n", encoding="utf-8")

    problems = get_plan(plan_client, token)["problems"]
    assert isinstance(problems, list)
    assert [(p["code"], p["ticket_ids"]) for p in problems] == [("invalid_ticket", ["T02"])]


def test_approve_with_problems_is_409_and_changes_nothing(
    plan_client: TestClient, token: str, plan_project: Path
) -> None:
    tickets = plan_project / "tickets"
    tickets.mkdir(exist_ok=True)
    files = [ticket(tickets, "T01", "T02"), ticket(tickets, "T02", "T01")]
    files.append(ticket(tickets, "T03", done_when=False))
    before = {path: path.read_bytes() for path in files}

    response = plan_client.post("/api/projects/demo/plan/approve", headers=auth(token))

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "plan_invalid"
    assert error["message"] == (
        "cannot approve the plan: cycle: T01 → T02 → T01; T03 has no 'Done when'"
    )
    assert error["problems"] == get_plan(plan_client, token)["problems"]
    assert [p["code"] for p in error["problems"]] == ["cycle", "missing_done_when"]
    assert {path: path.read_bytes() for path in files} == before


def test_a_clean_approve_makes_the_drafts_ready(
    plan_client: TestClient, token: str, plan_project: Path
) -> None:
    nothing = plan_client.post("/api/projects/demo/plan/approve", headers=auth(token))
    assert (nothing.status_code, nothing.json()) == (
        409,
        {"error": {"code": "conflict", "message": "nothing to approve"}},
    )
    tickets = plan_project / "tickets"
    tickets.mkdir(exist_ok=True)
    ticket(tickets, "T01")
    ticket(tickets, "T02", "T01")

    ok = plan_client.post("/api/projects/demo/plan/approve", headers=auth(token))

    assert (ok.status_code, ok.json()) == (200, {"approved": ["T01", "T02"]})
    for path in tickets.iterdir():
        assert "status: ready\n" in path.read_text(encoding="utf-8")
    missing = plan_client.post("/api/projects/nope/plan/approve", headers=auth(token))
    assert missing.status_code == 404


@pytest.mark.usefixtures("git_identity")
def test_the_draft_shows_its_stack_until_it_is_approved(
    empty_project: Path, git_repo: Path, token: str, tmp_path: Path
) -> None:
    settings = load_settings()
    planner = FakeRunner(
        [
            stack_transcript(tmp_path / "stack.jsonl"),
            dashboard_without_commands(tmp_path / "plan.jsonl"),
        ]
    )
    agents = Agents(implementer=planner, reviewer=planner, planner=planner)
    app = create_app(settings, token=token, agents=agents)
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        mine = empty_project / "tickets" / "T50-mine.md"
        mine.write_text(
            "---\nid: T50\ntitle: Mine\nphase: 0\ndepends_on: []\nstatus: ready\nestimate_h: 1\n"
            "---\n\n## Done when\n- [ ] It works\n",
            encoding="utf-8",
        )
        detail = client.get("/api/projects/demo", headers=auth(token)).json()
        assert (detail["next_ticket"], detail["idle"]) == (None, None)  # nothing can run it yet
        mine.unlink()

        assert get_plan(client, token)["stack"] is None
        client.post("/api/projects/demo/plan/generate", headers=auth(token))
        app.state.plans.wait("demo", 30)
        plan = get_plan(client, token)
        assert plan["problems"] == []
        stack = plan["stack"]
        assert isinstance(stack, dict)
        assert (stack["template"], stack["summary"], stack["reason"]) == (
            "fixture",
            "A fixture",
            "It fits",
        )
        assert set(stack["commands"]) == {"install", "lint", "test"}
        assert (stack["languages"], stack["dependencies"], stack["setup_ticket"]) == ([], {}, None)
        detail = client.get("/api/projects/demo", headers=auth(token)).json()
        assert detail["next_ticket"] is None
        assert detail["idle"]["code"] == "plan_not_approved"

        response = client.post("/api/projects/demo/plan/approve", headers=auth(token))
        assert response.status_code == 200, response.text
        assert get_plan(client, token)["stack"] is None
        assert client.get("/api/projects/demo", headers=auth(token)).json()["next_ticket"] == "T01"
    assert "app/core/main.py" in run_git(git_repo, "ls-files")


def test_missing_files_show_until_they_are_committed(
    plan_client: TestClient, token: str, plan_project: Path, git_repo: Path, git_identity: None
) -> None:
    commit_file(git_repo, "docs/a.md", "# A\n", "docs")
    (plan_project / "tickets").mkdir(exist_ok=True)
    for ticket_id, paths in (("T01", "data/a.csv"), ("T02", "data/a.csv, docs/a.md")):
        (plan_project / "tickets" / f"{ticket_id}-x.md").write_text(
            f"---\nid: {ticket_id}\ntitle: X\nphase: 0\nstatus: draft\nestimate_h: 2\n"
            f"inputs: [{paths}]\n---\n\n## Done when\n- [ ] ok\n",
            encoding="utf-8",
        )
    missing = {"path": "data/a.csv", "state": "missing", "ticket_ids": ["T01", "T02"]}
    plan = get_plan(plan_client, token)
    assert (plan["missing_inputs"], plan["problems"]) == ([missing], [])
    (git_repo / "data").mkdir()
    (git_repo / "data" / "a.csv").write_text("1\n", encoding="utf-8")
    assert get_plan(plan_client, token)["missing_inputs"] == [{**missing, "state": "uncommitted"}]
    commit_file(git_repo, "data/a.csv", "1\n", "data")
    assert get_plan(plan_client, token)["missing_inputs"] == []

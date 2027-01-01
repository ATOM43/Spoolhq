"""The dev fake runner's scenarios, end to end through the API with the real gates."""

import json
import shlex
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from spoolhq.api import create_app
from spoolhq.core.config import load_settings
from spoolhq.devtools import SCENARIOS, dev_agents, fake_runner
from spoolhq.devtools.fake_runner import SCENARIOS_DIR, fill_review
from spoolhq.services.notes import parse_run_note
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import DiffReport, GatesReport, ReviewReport
from spoolhq.services.runloop.dependencies import is_pinned, manifest_specs
from tests.conftest import commit_file

ClientFactory = Callable[[str], TestClient]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def dev_project(run_project: Path, projects_dir: Path) -> Path:
    """``run_project`` whose test gate is real pytest on ``backend/tests``."""
    project = load_project("demo", projects_dir=projects_dir)
    pytest_cmd = [Path(sys.executable).as_posix(), "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    project.commands.test = shlex.join([*pytest_cmd, "backend/tests"])
    save_project(project, projects_dir=projects_dir)
    return run_project


@pytest.fixture
def dev_client(dev_project: Path, token: str) -> Iterator[ClientFactory]:
    clients: list[TestClient] = []

    def make(scenario: str) -> TestClient:
        settings = load_settings()
        app = create_app(
            settings, token=token, agents=dev_agents(scenario, delay_s=0), fake_runner=scenario
        )
        client = TestClient(app, base_url=f"http://127.0.0.1:{settings.port}")
        clients.append(client.__enter__())
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def run_next(client: TestClient, token: str) -> dict[str, Any]:
    assert client.post("/api/projects/demo/run/next", headers=auth(token)).status_code == 201
    for _ in range(600):
        current: dict[str, Any] = client.get(
            "/api/projects/demo/runs/current", headers=auth(token)
        ).json()
        if not current["working"]:
            return current
        time.sleep(0.05)
    raise AssertionError("the run did not end")


def test_every_implementer_scenario_returns_a_run_note() -> None:
    for name in {name for implementer, _ in SCENARIOS.values() for name in implementer}:
        final = json.loads((SCENARIOS_DIR / name).read_text(encoding="utf-8").splitlines()[-1])
        note = parse_run_note(final["result"], ["general"])
        assert note.progress
        expected = ["general"] * (2 if name == "implement-again.jsonl" else 1)
        assert [d.area for d in note.decisions] == expected, name


@pytest.mark.integration
@pytest.mark.parametrize(
    ("scenario", "status", "attempts"),
    [("happy", "done", 1), ("gate-retry", "done", 2), ("review-changes", "done", 2)],
)
def test_scenarios_that_merge(
    dev_client: ClientFactory, token: str, git_repo: Path, scenario: str, status: str, attempts: int
) -> None:
    client = dev_client(scenario)
    current = run_next(client, token)
    assert (current["run"]["status"], current["attempts"]) == (status, attempts)
    merged = (git_repo / "backend" / "tests" / "test_spoolhq_fake.py").read_text(encoding="utf-8")
    assert "raise AssertionError" not in merged
    if scenario == "review-changes":
        assert "test_fake_runner_review_fix" in merged
        reviewer = client.app.state.runloop.agents.reviewer  # type: ignore[attr-defined]
        assert len(reviewer.calls) == 2
    index = (git_repo / "DECISIONS.md").read_text(encoding="utf-8")
    general = (git_repo / "docs" / "decisions" / "general.md").read_text(encoding="utf-8")
    decisions = 2 if scenario == "review-changes" else 1
    assert index.count(" · docs/decisions/general.md") == general.count("\n00") == decisions
    assert "### T07 · Parse slugs" in (git_repo / "PROGRESS.md").read_text(encoding="utf-8")
    _check_reports(client, token, current["run"]["id"], scenario)
    ticket = client.get(
        f"/api/projects/demo/tickets/{current['run']['ticket_id']}", headers=auth(token)
    )
    assert ticket.json()["review_retries_left"] == (1 if scenario == "review-changes" else 2)


def _check_reports(client: TestClient, token: str, run_id: int, scenario: str) -> None:
    """Each attempt's reports match their schemas; the first attempt's say why it retried."""
    base = f"/api/projects/demo/runs/{run_id}/attempts"
    first = {
        name: client.get(f"{base}/1/{name}", headers=auth(token)) for name in ("gates", "diff")
    }
    gates = TypeAdapter(GatesReport).validate_python(first["gates"].json())
    diff = TypeAdapter(DiffReport).validate_python(first["diff"].json())
    assert [f.path for f in diff.files] == ["backend/tests/test_spoolhq_fake.py"]
    assert diff.files[0].status == "added" and diff.files[0].additions > 0
    test = next(r for r in gates.results if r.name == "test")
    if scenario == "gate-retry":
        assert test.state == "failed" and test.first_failure_line is not None
        assert "test_spoolhq_fake" in test.output.split("\n")[test.first_failure_line]
        missing = client.get(f"{base}/1/review", headers=auth(token))
        assert (missing.status_code, missing.json()["error"]["code"]) == (404, "not_ready")
    else:
        assert test.state == "passed" and test.duration_ms > 0
        review = TypeAdapter(ReviewReport).validate_python(
            client.get(f"{base}/1/review", headers=auth(token)).json()
        )
        verdict = "changes_requested" if scenario == "review-changes" else "approved"
        assert review.verdict == verdict and review.items
    events = client.get(f"/api/projects/demo/runs/{run_id}/events?attempt=1", headers=auth(token))
    started = [
        e["data"] for e in events.json()["items"] if e["type"] == "step" and e["data"].get("gate")
    ]
    assert [d["gate"] for d in started] == ["install", "lint", "test"]
    assert [d["name"] for d in started[-1]["done"]] == ["install", "format", "lint"]
    assert "pytest" in started[-1]["command"]


@pytest.mark.integration
def test_blocked_fails_the_gates_every_time(
    dev_client: ClientFactory, token: str, git_repo: Path
) -> None:
    current = run_next(dev_client("blocked"), token)
    assert current["run"]["status"] == "blocked"
    assert current["attempts"] == 2  # the same failure twice: no progress (T71)
    assert current["run"]["reason"].startswith("no progress: attempts 1 and 2 failed the same way")
    assert not (git_repo / "backend").exists()


@pytest.mark.integration
def test_a_scenario_writing_outside_the_worktree_blocks(
    dev_client: ClientFactory,
    token: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenarios = tmp_path / "scenarios"
    shutil.copytree(fake_runner.SCENARIOS_DIR, scenarios)
    implement = scenarios / "implement.jsonl"
    text = implement.read_text(encoding="utf-8")
    implement.write_text(text.replace('"backend/tests/', '"../../escape/'), encoding="utf-8")
    monkeypatch.setattr(fake_runner, "SCENARIOS_DIR", scenarios)

    current = run_next(dev_client("happy"), token)

    assert current["run"]["status"] == "blocked"
    assert current["run"]["reason"].startswith(
        "implementer error: policy not enforced: write outside the worktree: ../../escape/"
    )
    assert not any(tmp_path.rglob("escape"))


def test_plan_gives_a_valid_three_ticket_draft(plan_project: Path, token: str) -> None:
    settings = load_settings()
    app = create_app(settings, token=token, agents=dev_agents("plan", delay_s=0))
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        response = client.post("/api/projects/demo/plan/generate", headers=auth(token))
        assert response.status_code == 202
        client.app.state.plans.wait("demo", 30)  # type: ignore[attr-defined]
        plan = client.get("/api/projects/demo/plan", headers=auth(token)).json()
    assert (plan["state"], plan["ticket_count"], plan["problems"]) == ("draft", 3, [])


@pytest.mark.usefixtures("git_identity")
def test_ui_spec_writes_a_spec_and_plans_again_after_it(ui_project: Path, token: str) -> None:
    settings = load_settings()
    app = create_app(settings, token=token, agents=dev_agents("ui-spec", delay_s=0))
    base = "/api/projects/demo/plan"
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        for tickets in (["T01", "T02", "T03"], ["T01", "T02", "T03", "T04", "T05", "T06"]):
            assert client.post(f"{base}/generate", headers=auth(token)).status_code == 202
            client.app.state.plans.wait("demo", 30)  # type: ignore[attr-defined]
            listed = client.get("/api/projects/demo/tickets", headers=auth(token)).json()
            assert [ticket["id"] for ticket in listed["tickets"]] == tickets
            assert client.get(base, headers=auth(token)).json()["problems"] == []
            fields = [
                (t["meta"]["screens"], t["meta"]["ui_shell"], t["meta"]["depends_on"])
                for t in listed["tickets"][-3:]
            ]
            first = len(tickets) == 3
            assert fields == [
                ([], False, []),
                (["greeting"], first, [tickets[-3]] if first else ["T04", "T02"]),
                (["greeting-history"], False, [tickets[-3], "T02"]),
            ]
            client.post(f"{base}/approve", headers=auth(token)).raise_for_status()
        spec = client.get(f"{base}/ui-spec", headers=auth(token)).json()
    assert [screen["id"] for screen in spec["screens"]] == ["greeting", "greeting-history"]
    assert spec["problems"] == []


def test_ticket_draft_drafts_one_or_two_linked_tickets(run_project: Path, token: str) -> None:
    settings = load_settings()
    app = create_app(settings, token=token, agents=dev_agents("ticket-draft", delay_s=0))
    base = "/api/projects/demo/tickets/draft"
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        found = []
        for request in ("add CSV export", "Split: add CSV export"):
            started = client.post(base, json={"request": request}, headers=auth(token))
            job = client.app.state.drafts.wait("demo", started.json()["job_id"], 30)  # type: ignore[attr-defined]
            found.append([(d.ref, d.depends_on, d.problems) for d in job.drafts])
    assert found == [[("D1", (), ())], [("D1", (), ()), ("D2", ("D1",), ())]]


PLANNER = ("plan.jsonl", "plan-ui.jsonl", "ticket-draft.jsonl", "design.jsonl")


def test_every_scenario_has_its_transcripts() -> None:
    assert list(SCENARIOS) == [
        "happy",
        "gate-retry",
        "review-changes",
        "blocked",
        "plan",
        "ticket-draft",
        "ui-spec",
        "stack",
        "new-stack",
        "long-description",
    ]
    for implementer, reviewer in SCENARIOS.values():
        for name in (*implementer, *reviewer, *PLANNER):
            assert (fake_runner.SCENARIOS_DIR / name).is_file()


PROMPT = """<done_when>
1. `just test` passes (checked by the gates: test)

2. parse_slug exists

3. it has tests
</done_when>"""


def test_fill_review_fits_the_prompts_items() -> None:
    approve = fill_review(PROMPT, "@@ITEMS@@")
    assert approve.count('\\"result\\": \\"met\\"') == 3
    changes = fill_review(PROMPT, "@@ITEMS_ONE_NOT_MET@@")
    # Item 1 is checked by the gates, so item 2 is the unmet one.
    assert '{\\"index\\": 2, \\"result\\": \\"not_met\\"' in changes
    assert fill_review("no list", "@@ITEMS@@") == "[]"
    # The gate's mark ends an item that wraps, so it is on the item's last line.
    wrapped = fill_review(PROMPT.replace("passes (", "passes\nhere ("), "@@ITEMS_ONE_NOT_MET@@")
    assert wrapped == changes


@pytest.mark.integration
def test_a_hand_added_ticket_runs_without_a_spec(
    dev_client: ClientFactory, token: str, dev_project: Path, git_repo: Path
) -> None:
    """Tickets only: the starter CONTEXT.md, no plan, one ticket added through the API."""
    for path in (dev_project / "tickets").iterdir():
        path.unlink()
    client = dev_client("happy")
    assert not client.get("/api/projects/demo", headers=auth(token)).json().get("has_spec")
    added = client.post(
        "/api/projects/demo/tickets",
        json={"title": "Add a fake test", "done_when": "- [ ] A test exists"},
        headers=auth(token),
    )
    assert (added.status_code, added.json()["id"]) == (201, "T01")
    current = run_next(client, token)
    assert (current["run"]["ticket_id"], current["run"]["status"]) == ("T01", "done")
    assert (git_repo / "backend" / "tests" / "test_spoolhq_fake.py").is_file()
    implementer = client.app.state.runloop.agents.implementer  # type: ignore[attr-defined]
    prompt = implementer.calls[0][0]
    assert "Add a fake test" in prompt
    assert "<spec>\n" not in prompt and "## The project spec" not in prompt


@pytest.mark.usefixtures("git_identity")
def test_stack_plans_an_empty_project(empty_project: Path, token: str) -> None:
    settings = load_settings()
    app = create_app(settings, token=token, agents=dev_agents("stack", delay_s=0))
    base = "/api/projects/demo/plan"
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        client.post(f"{base}/generate", headers=auth(token)).raise_for_status()
        app.state.plans.wait("demo", 30)
        plan = client.get(base, headers=auth(token)).json()
        assert (plan["stack"]["template"], plan["ticket_count"]) == ("fixture", 3)
        client.post(f"{base}/approve", headers=auth(token)).raise_for_status()


@pytest.mark.usefixtures("git_identity", "fake_programs")
def test_new_stack_plans_a_project_that_its_setup_transcript_fits(
    empty_project: Path, token: str
) -> None:
    settings = load_settings()
    app = create_app(settings, token=token, agents=dev_agents("new-stack", delay_s=0))
    base = "/api/projects/demo/plan"
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as client:
        client.post(f"{base}/generate", headers=auth(token)).raise_for_status()
        app.state.plans.wait("demo", 30)
        plan = client.get(base, headers=auth(token)).json()
        assert plan["problems"] == [] and plan["ticket_count"] == 3
        assert plan["stack"] == {
            "template": None,
            "existing": False,
            "summary": "A small Python project, tested with pytest and checked with ruff",
            "reason": "The fake runner says that no template fits.",
            "commands": plan["stack"]["commands"],
            "languages": ["python"],
            "dependencies": {"python": ["pytest", "ruff"]},
            "setup_ticket": "T01",
        }
        client.post(f"{base}/approve", headers=auth(token)).raise_for_status()
        assert client.get(base, headers=auth(token)).json()["stack"] is None

    lines = (SCENARIOS_DIR / "implement-setup.jsonl").read_text(encoding="utf-8").splitlines()
    blocks = [b for m in map(json.loads, lines[1:-1]) for b in m["message"]["content"]]
    written = {
        b["input"]["file_path"]: b["input"]["content"] for b in blocks if b["type"] == "tool_use"
    }
    specs = manifest_specs("pyproject.toml", written["pyproject.toml"])
    assert set(specs) == {"pytest", "ruff"}
    assert all(is_pinned("pyproject.toml", spec) for spec in specs.values())


@pytest.mark.parametrize("scenario", ["happy", "ui-spec", "long-description"])
def test_it_describes_a_project(dev_client: ClientFactory, token: str, scenario: str) -> None:
    client = dev_client(scenario)
    base = "/api/projects/demo/context"
    repo = load_project("demo", projects_dir=load_settings().projects_dir).repo_path
    (repo / "src").mkdir()
    commit_file(repo, "src/app.py", "x = 1\n", "code")
    started = client.post(f"{base}/draft", json={}, headers=auth(token))
    assert started.status_code == 202, started.text
    for _ in range(600):
        view = client.get(base, headers=auth(token)).json()
        if view["job"]["state"] != "running":
            break
        time.sleep(0.02)
    assert (view["job"]["state"], view["job"]["error"]) == ("succeeded", None)
    assert view["state"] == "unconfirmed" and len(view["unconfirmed"]) >= 1
    assert len(view["shortened"]) == (40 if scenario == "long-description" else 0)

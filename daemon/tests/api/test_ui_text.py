"""Editing the UI spec's text (T107): ETag, when it is read-only, and saving errors."""

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from spoolhq.api import create_app
from spoolhq.core.config import load_settings
from spoolhq.services.runloop.planning import _Job
from spoolhq.services.runs import RunStatus
from tests.conftest import UI_SPEC

URL = "/api/projects/demo/plan/ui-spec/text"
APPROVED = "The UI spec is approved. To change it, generate a new plan"
EDITED = UI_SPEC + "\nMine.\n"


@pytest.fixture
def client(ui_project: Path, token: str) -> Iterator[TestClient]:
    settings = load_settings()
    headers = {"Authorization": f"Bearer {token}"}
    url = f"http://127.0.0.1:{settings.port}"
    (ui_project / "UI.md").write_text(UI_SPEC, encoding="utf-8", newline="\n")
    with TestClient(create_app(settings, token=token), base_url=url, headers=headers) as client:
        yield client


def ticket(workspace: Path, status: str) -> None:
    text = f"---\nid: T01\ntitle: X\nphase: 0\nstatus: {status}\nestimate_h: 2\n---\n\n"
    path = workspace / "tickets" / "T01-x.md"
    path.write_text(f"{text}## Done when\n- [ ] ok\n", encoding="utf-8")


def read_only(client: TestClient) -> str | None:
    """The reason in the GET, which a PUT gives too."""
    got = client.get(URL)
    reason: str | None = got.json()["read_only"]
    put = client.put(URL, json={"content": EDITED}, headers={"If-Match": got.headers["ETag"]})
    if reason is None:
        assert put.status_code == 200
        assert client.get(URL).json() == {"content": EDITED, "read_only": None}
    else:
        assert (put.status_code, put.json()["error"]["message"]) == (409, reason)
        assert client.get(URL).headers["ETag"] == got.headers["ETag"]
    return reason


def test_saved_as_it_is_and_a_conflict_with_a_wrong_etag(
    client: TestClient, ui_project: Path
) -> None:
    first = client.get(URL)
    assert first.json() == {"content": UI_SPEC, "read_only": None}
    broken = UI_SPEC.replace("status: new\nreference", "status: odd\nreference")
    old = {"If-Match": first.headers["ETag"]}
    saved = client.put(URL, json={"content": broken}, headers=old)
    assert saved.status_code == 200 and (ui_project / "UI.md").read_text("utf-8") == broken
    problems = client.get("/api/projects/demo/plan/ui-spec").json()["problems"]
    assert [p["line"] for p in problems] == [13]

    conflict = client.put(URL, json={"content": "x"}, headers=old)
    error = conflict.json()["error"]
    assert (conflict.status_code, error["code"]) == (412, "edit_conflict")
    assert error["current"]["content"] == broken and error["etag"] == saved.headers["ETag"]
    assert client.put(URL, json={"content": "x"}).status_code == 428
    assert (ui_project / "UI.md").read_text("utf-8") == broken


def test_read_only_while_planning(client: TestClient) -> None:
    plans = client.app.state.plans  # type: ignore[attr-defined]
    release = threading.Event()
    worker = threading.Thread(target=release.wait, daemon=True)
    worker.start()
    plans._jobs["demo"] = _Job(1, worker, threading.Event())
    try:
        assert (read_only(client) or "").startswith("Planning is running")
        with pytest.raises(Exception, match="Planning is running"), plans.not_planning("demo"):
            pass
    finally:
        release.set()
        worker.join()
    assert read_only(client) is None


@pytest.mark.parametrize(
    ("status", "last", "written", "reason"),
    [
        ("draft", None, None, None),
        ("draft", RunStatus.DONE, None, None),
        ("ready", None, None, APPROVED),
        ("done", RunStatus.DONE, None, APPROVED),
        ("ready", RunStatus.BLOCKED, "2020-01-01T00:00:00+00:00", None),
        # The failed run is older than the plan that was approved.
        ("ready", RunStatus.BLOCKED, "2099-01-01T00:00:00+00:00", APPROVED),
    ],
)
def test_read_only_once_approved(
    client: TestClient,
    ui_project: Path,
    status: str,
    last: RunStatus | None,
    written: str | None,
    reason: str | None,
) -> None:
    (ui_project / "tickets").mkdir(exist_ok=True)
    ticket(ui_project, status)
    if last is not None:
        log = client.app.state.runs.open(ui_project).run_log  # type: ignore[attr-defined]
        log.set_run_status(log.start_plan_run(planner=True).id, last, "x")
    if written is not None:
        plan = ui_project / ".spoolhq" / "plan.json"
        plan.write_text(f'{{"generated_at": "{written}", "tickets": {{}}}}', encoding="utf-8")
    assert read_only(client) == reason


def test_a_file_that_saving_would_damage_is_read_only(client: TestClient, ui_project: Path) -> None:
    (ui_project / "UI.md").write_bytes(b"\xff\xfe# UI spec\n")
    assert "not UTF-8" in (read_only(client) or "")
    (ui_project / "UI.md").write_bytes(b"x" * (1024 * 1024 + 1))
    assert "over 1 MB" in (read_only(client) or "")
    (ui_project / "UI.md").write_text(UI_SPEC, encoding="utf-8", newline="\n")
    assert read_only(client) is None
    lone = client.put(
        URL,
        content=b'{"content": "\\ud800"}',
        headers={"If-Match": client.get(URL).headers["ETag"], "Content-Type": "application/json"},
    )
    assert lone.status_code == 409
    (ui_project / "UI.md").unlink()
    assert client.get(URL).status_code == 404
    assert client.put(URL, json={"content": "x"}, headers={"If-Match": '"x"'}).status_code == 404


def test_turned_off_there_is_no_text(client: TestClient, projects_dir: Path) -> None:
    from spoolhq.services.projects import load_project, save_project

    settings = load_project("demo", projects_dir=projects_dir)
    settings.context.ui_spec = False
    save_project(settings, projects_dir=projects_dir)
    assert "turned off" in client.get(URL).json()["error"]["message"]
    assert client.get("/api/projects/demo/ui-references").json()["enabled"] is False

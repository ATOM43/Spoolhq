"""The routes of a project's features: the same results and refusals as ``spool feature``."""

import json
import re
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spoolhq.api import create_app
from spoolhq.api.params import FeatureId
from spoolhq.cli import app as cli
from spoolhq.core.config import load_settings
from spoolhq.core.ids import BRIEF_ID_RE
from spoolhq.services.agents import FakeRunner
from spoolhq.services.runloop import Agents
from spoolhq.services.runloop.planning import _Job
from tests.conftest import FakeBackend, answered, plan_transcript
from tests.repo_plan import snapshot
from tests.services.planner.test_features import (
    BRIEF,
    TASK,
    library,  # noqa: F401 - a fixture
    planned,
    write,
)

URL = "/api/projects/demo/features"
F01 = f"{URL}/F01"
NEW = {"title": "Loan reminders", "text": BRIEF}
FEATURE = "feature: F01\n"
ROUTES = [
    ("GET", URL, None),
    ("POST", URL, NEW),
    ("GET", F01, None),
    ("PUT", F01, NEW),
    ("POST", f"{F01}/plan", None),
    ("POST", f"{F01}/discard", {"edited": []}),
]


@pytest.fixture
def api(
    library: Path,  # noqa: F811
    token: str,
    tmp_path: Path,
    fake_backend: FakeBackend,
) -> Iterator[TestClient]:
    """The daemon with a planner that answers with T03."""
    answer = answered({"tickets": [planned("T03")]}, TASK)
    runner = FakeRunner(plan_transcript(tmp_path / "answer.jsonl", answer))
    fake_backend("claude-code-cli", runner)
    settings = load_settings()
    app = create_app(settings, token=token, agents=Agents(runner, runner, runner))
    url = f"http://127.0.0.1:{settings.port}"
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app, base_url=url, headers=headers) as client:
        yield client


def message(response: Any, status: int = 409) -> str:
    assert response.status_code == status, response.text
    return str(response.json()["error"]["message"])


def spool(*args: str) -> str:
    """What the CLI says when it refuses."""
    result = CliRunner().invoke(cli, ["feature", *args])
    assert result.exit_code == 1, result.output
    return result.output.replace("planning… (this can take a few minutes)\n", "").strip()


def test_add_read_edit_and_discard(api: TestClient, library: Path) -> None:  # noqa: F811
    before = snapshot(library)
    made = api.post(URL, json=NEW)
    assert made.status_code == 201
    body = made.json()
    assert body == {
        "id": "F01",
        "kind": "feature",
        "title": "Loan reminders",
        "created": body["created"],
        "text": BRIEF,
        "happened": None,
        "expected": None,
        "steps": None,
        "errors": [],
        "state": "draft",
        "approved": False,
        "tickets": [],
        "edited": [],
        "plan_blocked": None,
        "edit_blocked": None,
        "discard_blocked": None,
    }
    read = api.get(F01)
    assert (read.json(), read.headers["ETag"]) == (body, made.headers["ETag"])

    other = {"title": "Late loans", "text": "Other."}
    edited = api.put(F01, json=other, headers={"If-Match": read.headers["ETag"]})
    assert (edited.status_code, edited.json()) == (200, {**body, **other})
    assert edited.headers["ETag"] == api.get(F01).headers["ETag"] != read.headers["ETag"]

    write(library, "T34", "draft", more=FEATURE)
    found = api.get(URL).json()
    keys = ("id", "kind", "title", "created", "state", "approved", "tickets")
    now = api.get(F01).json()
    assert found == {"features": [{key: now[key] for key in keys}], "invalid": []}
    assert (now["tickets"], now["edited"]) == (["T34"], ["T34"])

    there = snapshot(library)
    for old in ([], ["T34", "T35"]):
        refused = api.post(f"{F01}/discard", json={"edited": old})
        assert message(refused) == "The drafts of F01 changed. Look at them again"
    assert api.post(f"{F01}/discard", json={}).status_code == 422
    assert snapshot(library) == there
    gone = api.post(f"{F01}/discard", json={"edited": ["T34"]})
    assert (gone.status_code, gone.json()) == (200, {"tickets": ["T34"], "edited": ["T34"]})
    assert snapshot(library) == before


def test_an_edited_ui_spec_is_named_and_agreed_to(api: TestClient, library: Path) -> None:  # noqa: F811
    api.post(URL, json=NEW)
    (library / ".spoolhq").mkdir(exist_ok=True)
    (library / "UI.md").write_bytes(b"Mine.\n")
    record = {"draft": "x", "feature": {"feature": "F01", "commit": None, "present": "x"}}
    (library / ".spoolhq/ui-spec.json").write_text(json.dumps(record), encoding="utf-8")
    assert api.get(F01).json()["edited"] == ["UI.md"]
    refused = api.post(f"{F01}/discard", json={"edited": []})
    assert message(refused) == "The drafts of F01 changed. Look at them again"
    assert (library / "UI.md").read_bytes() == b"Mine.\n"
    gone = api.post(f"{F01}/discard", json={"edited": ["UI.md"]})
    assert gone.json() == {"tickets": [], "edited": ["UI.md"]}
    assert not (library / "UI.md").exists()


def test_an_edit_needs_the_present_etag(api: TestClient, library: Path) -> None:  # noqa: F811
    old = api.post(URL, json=NEW).headers["ETag"]
    assert api.put(F01, json=NEW).status_code == 428
    present = api.put(F01, json={**NEW, "text": "Other."}, headers={"If-Match": old})
    before = snapshot(library)
    refused = api.put(F01, json=NEW, headers={"If-Match": old})
    assert refused.status_code == 412
    error = refused.json()["error"]
    assert (error["code"], error["etag"]) == ("edit_conflict", present.headers["ETag"])
    assert (error["current"]["text"], error["current"]["id"]) == ("Other.", "F01")
    assert snapshot(library) == before


def test_what_is_not_allowed_is_listed_whole(api: TestClient) -> None:
    bad = {"title": "x\x1b", "text": " "}
    etag = {"If-Match": api.post(URL, json=NEW).headers["ETag"]}
    for response in (api.post(URL, json=bad), api.put(F01, json=bad, headers=etag)):
        lines = message(response, 422).splitlines()
        assert len(lines) == 2 and "\x1b" not in response.text
        assert "title: must be one line" in lines[0] and "must not be empty" in lines[1]


@pytest.mark.parametrize(("method", "url", "body"), ROUTES)
def test_no_token_and_what_is_unknown(
    api: TestClient,
    library: Path,  # noqa: F811
    method: str,
    url: str,
    body: Any,
) -> None:
    before = snapshot(library)

    def ask(where: str, **more: str) -> Any:
        return api.request(method, where, json=body, headers={"If-Match": "x", **more})

    assert ask(url, Authorization="").status_code == 401
    assert message(ask(url.replace("demo", "nope")), 404) == "no project 'nope'"
    if "F01" in url:
        assert message(ask(url), 404) == "no feature F01 in project 'demo'"
        for bad in ("F1", "f01", "F٠١", "F01x"):
            assert ask(url.replace("F01", bad)).status_code == 422
        assert ask(url.replace("F01", "..%2Fx")).status_code in (404, 405)
    assert snapshot(library) == before


def test_the_pattern_of_an_id_is_the_services_own() -> None:
    [path] = FeatureId.__metadata__  # type: ignore[attr-defined]
    pattern = next(m.pattern for m in path.metadata if hasattr(m, "pattern"))
    for value in ("F01", "F100", "F1", "f01", "F", "xF01", "F01x"):
        assert bool(re.search(pattern, value)) == bool(BRIEF_ID_RE.fullmatch(value))


# --- refusals -------------------------------------------------------------------------------

APPROVED = "F01 is approved. Describe the change as a new feature"


def _approved(library: Path) -> None:  # noqa: F811
    write(library, "T34", "ready", more=FEATURE)


def _needed(library: Path) -> None:  # noqa: F811
    write(library, "T34", "draft", more=FEATURE)
    write(library, "T40", "ready", more="depends_on: [T34]\n")


def _unreadable_ticket(library: Path) -> None:  # noqa: F811
    (library / "tickets/T09-x.md").write_bytes(b"\xff")


def _other_plan(library: Path) -> None:  # noqa: F811
    write(library, "T34", "draft", more="feature: F02\n")


def _damaged(library: Path) -> None:  # noqa: F811
    (library / "features/F01-loan-reminders.md").write_bytes(b"\xff")


def _no_product(library: Path) -> None:  # noqa: F811
    (library / "CONTEXT.md").unlink()


@pytest.mark.parametrize(
    ("make", "blocked"),
    [
        (_approved, {"plan": APPROVED, "edit": APPROVED, "discard": "can't be discarded"}),
        (_needed, {"discard": "T40 depends on T34, which belongs to F01. Change T40 first"}),
        (_unreadable_ticket, {"plan": "some ticket files are invalid", "discard": "T09-x.md"}),
        (_other_plan, {"plan": "Approve or discard the drafts of F02 first"}),
        (_damaged, {"plan": "not UTF-8 text", "edit": "not UTF-8 text"}),
        (_no_product, {"plan": "Describe the project first"}),
    ],
)
def test_a_refusal_has_the_same_words_everywhere(
    api: TestClient,
    library: Path,  # noqa: F811
    make: Callable[[Path], None],
    blocked: dict[str, str],
) -> None:
    etag = {"If-Match": api.post(URL, json=NEW).headers["ETag"]}
    make(library)
    before = snapshot(library)
    found = api.get(F01).json()
    asks: dict[str, tuple[Callable[[], Any], tuple[str, ...]]] = {
        "plan": (lambda: api.post(f"{F01}/plan"), ("plan", "demo", "F01")),
        "edit": (
            lambda: api.put(F01, json=NEW, headers=etag),
            ("edit", "demo", "F01", "--title", "x"),
        ),
        "discard": (
            lambda: api.post(f"{F01}/discard", json={"edited": found["edited"]}),
            ("discard", "demo", "F01", "--yes"),
        ),
    }
    for action, (route, command) in asks.items():
        reason = found[f"{action}_blocked"]
        if action not in blocked:
            assert reason is None, reason
            continue
        assert blocked[action] in reason
        assert message(route()) == reason
        assert spool(*command) == f"error: {reason}"
    assert snapshot(library) == before


def test_a_planner_that_cannot_run(
    api: TestClient, fake_backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.post(URL, json=NEW)
    runner = FakeRunner([])
    runner.model = None  # type: ignore[attr-defined]
    fake_backend("claude-code-cli", runner)
    monkeypatch.setattr(api.app.state.plans, "runner", None)  # type: ignore[attr-defined]
    reason = api.get(F01).json()["plan_blocked"]
    assert reason.startswith("the planner can't run: ")
    assert message(api.post(f"{F01}/plan")) == reason
    assert spool("plan", "demo", "F01") == f"error: {reason}"


def test_a_damaged_brief_is_listed_and_can_be_discarded(
    api: TestClient,
    library: Path,  # noqa: F811
) -> None:
    before = snapshot(library)
    api.post(URL, json=NEW)
    _damaged(library)
    write(library, "T34", "draft", more=FEATURE)
    (library / "features/notes.md").write_text("x", encoding="utf-8")
    invalid = api.get(URL).json()["invalid"]
    assert [(file["id"], file["file_name"]) for file in invalid] == [
        ("F01", "F01-loan-reminders.md"),
        (None, "notes.md"),
    ]
    found = api.get(F01)
    body = found.json()
    assert (body["title"], body["text"], body["created"]) == (None, None, None)
    assert body["errors"] == invalid[0]["errors"] and "ETag" not in found.headers
    assert api.post(f"{F01}/discard", json={"edited": body["edited"]}).status_code == 200
    (library / "features/notes.md").unlink()
    assert snapshot(library) == before


# --- work in the daemon ---------------------------------------------------------------------


def test_planning_through_the_route(api: TestClient, library: Path) -> None:  # noqa: F811
    """T02 is running beside it."""
    before = snapshot(library / "tickets")
    api.post(URL, json=NEW)
    started = api.post(f"{F01}/plan")
    assert started.status_code == 202
    assert started.json()["run"]["kind"] == "plan"
    api.app.state.plans.wait("demo", 30)  # type: ignore[attr-defined]
    found = api.get(F01).json()
    assert (found["tickets"], found["edited"]) == (["T03"], [])
    written = (library / "tickets/T03-planned-t03.md").read_bytes()
    assert api.post(f"{F01}/discard", json={"edited": []}).json()["tickets"] == ["T03"]
    assert snapshot(library / "tickets") == before

    api.post(URL, json=NEW)
    result = CliRunner().invoke(cli, ["feature", "plan", "demo", "F01"])
    assert result.exit_code == 0, result.output
    assert (library / "tickets/T03-planned-t03.md").read_bytes() == written


def test_work_in_the_daemon_stands_in_the_way(
    api: TestClient,
    library: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    etag = {"If-Match": api.post(URL, json=NEW).headers["ETag"]}
    before = snapshot(library)

    def discard() -> str:
        return message(api.post(f"{F01}/discard", json={"edited": []}))

    registry = api.app.state.runs  # type: ignore[attr-defined]
    for why in ("the plan is being moved", "it is being deleted"):
        assert registry.hold("demo", why)
        reason = f"Nothing can start in 'demo': {why}"
        found = api.get(F01).json()
        assert {found[f"{a}_blocked"] for a in ("plan", "edit", "discard")} == {reason}
        assert discard() == reason == message(api.post(f"{F01}/plan"))
        assert message(api.put(F01, json=NEW, headers=etag)) == reason
        registry.release("demo")

    plans = api.app.state.plans  # type: ignore[attr-defined]
    release = threading.Event()
    thread = threading.Thread(target=release.wait, daemon=True)
    thread.start()
    monkeypatch.setitem(plans._jobs, "demo", _Job(7, thread, threading.Event()))
    found = api.get(F01).json()
    assert discard() == found["discard_blocked"] == "Cancel planning first"
    assert message(api.post(f"{F01}/plan")) == found["plan_blocked"]
    assert "already being generated" in found["plan_blocked"] and found["edit_blocked"] is None
    release.set()
    thread.join()
    assert snapshot(library) == before
    assert api.post(f"{F01}/discard", json={"edited": []}).status_code == 200


def test_a_brief_that_is_gone(api: TestClient, library: Path) -> None:  # noqa: F811
    write(library, "T34", "draft", more=FEATURE)
    gone = "The brief of F01 is gone"
    assert api.get(URL).json() == {
        "features": [],
        "invalid": [{"id": "F01", "kind": "feature", "file_name": None, "errors": [gone]}],
    }
    found = api.get(F01).json()
    assert (found["title"], found["errors"], found["edited"]) == (None, [gone], ["T34"])
    assert (found["plan_blocked"], found["edit_blocked"]) == (gone, gone)
    assert found["discard_blocked"] is None
    assert message(api.post(f"{F01}/plan")) == gone
    assert message(api.put(F01, json=NEW, headers={"If-Match": '"x"'})) == gone
    assert api.post(f"{F01}/discard", json={"edited": ["T34"]}).status_code == 200
    assert message(api.get(F01), 404).startswith("no feature F01")


# --- bugs -----------------------------------------------------------------------------------

BUG = {"kind": "bug", "title": "Late", "happened": "It was 20.", "expected": "At most 5."}
B01 = f"{URL}/B01"


def test_a_bug_has_three_fields_in_place_of_the_text(api: TestClient, library: Path) -> None:  # noqa: F811
    api.post(URL, json=NEW)
    made = api.post(URL, json=BUG)
    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["id"], body["steps"]) == ("B01", "")
    assert {key: body[key] for key in BUG} == BUG
    assert body["text"].startswith("## What happened\n\nIt was 20.")
    assert body["plan_blocked"] is None
    edited = api.put(
        B01, json={**BUG, "steps": "## Return it"}, headers={"If-Match": made.headers["ETag"]}
    )
    assert edited.json()["steps"] == "#### Return it"
    old = api.put(B01, json=BUG, headers={"If-Match": made.headers["ETag"]})
    assert old.status_code == 412 and old.json()["error"]["current"]["steps"] == "#### Return it"

    (library / "bugs/B02-x.md").write_text("x", encoding="utf-8")
    write(library, "T34", "draft", more="feature: B03\n")
    found = api.get(URL).json()
    assert [(f["id"], f["kind"]) for f in found["features"]] == [("F01", "feature"), ("B01", "bug")]
    assert [(f["id"], f["kind"], f["file_name"]) for f in found["invalid"]] == [
        ("B02", "bug", "B02-x.md"),
        ("B03", "bug", None),
    ]
    assert api.post(f"{B01}/discard", json={"edited": []}).status_code == 200
    assert message(api.get(B01), 404) == "no bug B01 in project 'demo'"


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ({**BUG, "expected": " "}, "Say what should have happened"),
        ({"kind": "bug", "title": "x"}, "Say what happened\nSay what should have happened"),
        ({**BUG, "text": "x"}, "a bug has happened, expected and steps, not text"),
        ({**NEW, "steps": "x"}, "a feature has text, not happened, expected and steps"),
        ({"title": "x"}, "a feature needs text"),
        ({**BUG, "kind": "chore"}, "'feature' or 'bug'"),
    ],
)
def test_what_a_body_lacks(api: TestClient, library: Path, body: Any, why: str) -> None:  # noqa: F811
    assert why in message(api.post(URL, json=body), 422)
    assert not (library / "bugs").exists() and not (library / "features").exists()


def test_a_kind_stays(api: TestClient, library: Path) -> None:  # noqa: F811
    for body, other, why in (
        (NEW, BUG, "F01 is a feature, and stays one"),
        (BUG, NEW, "B01 is a bug, and stays one"),
    ):
        made = api.post(URL, json=body)
        before = snapshot(library)
        url = f"{URL}/{made.json()['id']}"
        refused = api.put(url, json=other, headers={"If-Match": made.headers["ETag"]})
        assert message(refused, 422) == why
        assert snapshot(library) == before

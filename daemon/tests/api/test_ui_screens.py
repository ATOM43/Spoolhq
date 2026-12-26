"""One ticket names its screens (T108): the list, creating, editing, and what it then gets."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.planner import PLAN_FILE, approve_plan
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import ticket_ui
from spoolhq.services.tickets import load_ticket
from spoolhq.services.uispec import SPEC_FILE, parse_ui_spec, split_spec
from tests.api.test_tickets import auth, edit, write_ticket
from tests.conftest import UI_SPEC, commit_file, run_git

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

BASE = "/api/projects/demo"
SPEC = """# UI spec

## Shell
status: existing
source: src/app.tsx

Header and navigation.

## Screen: books
route: /books
status: existing
source: src/books.tsx
reference: none

A table of books.

## Screen: book-detail
route: none
status: new
from: books
reference: none

One book.
"""
BOOKS = "docs/ui/screens/books.md"
UNKNOWN = "'bookz' is not a screen of the UI spec, which has: books, book-detail"
NO_SPEC = "This project has no UI spec, so a ticket can't name screens"
NEW: dict[str, Any] = {"title": "One", "done_when": "- [ ] works"}


@pytest.fixture
def spec(git_repo: Path, workspace: Path) -> Path:
    """``SPEC`` committed on ``main``."""
    parsed = parse_ui_spec(SPEC).spec
    assert parsed is not None
    (git_repo / "docs/ui/screens").mkdir(parents=True)
    for path, text in split_spec(parsed, {}).items():
        commit_file(git_repo, path, text, f"spec: {path}")
    return git_repo


class Api:
    def __init__(self, client: TestClient, token: str, workspace: Path) -> None:
        self.client, self.token, self.tickets = client, token, workspace / "tickets"

    def screens(self) -> tuple[list[str], str | None]:
        found = self.client.get(f"{BASE}/ui-screens", headers=auth(self.token)).json()
        return [s["id"] for s in found["screens"]], (found["reason"] or {}).get("message")

    def add(self, **fields: Any) -> Any:
        return self.client.post(
            f"{BASE}/tickets", json={**NEW, **fields}, headers=auth(self.token)
        ).json()

    def refused(self, **fields: Any) -> tuple[str, str]:
        before = sorted(self.tickets.iterdir())
        error = self.add(**fields)["error"]
        assert sorted(self.tickets.iterdir()) == before
        return error["field"], error["message"]


@pytest.fixture
def api(client: TestClient, token: str, workspace: Path) -> Api:
    return Api(client, token, workspace)


def test_the_list_has_every_status(api: Api, spec: Path) -> None:
    found = api.client.get(f"{BASE}/ui-screens", headers=auth(api.token)).json()
    assert found == {
        "screens": [
            {"id": "books", "route": "/books", "status": "existing"},
            {"id": "book-detail", "route": None, "status": "new"},
        ],
        "reason": None,
    }
    assert api.client.get(f"{BASE}/ui-screens").status_code == 401
    missing = api.client.get("/api/projects/nope/ui-screens", headers=auth(api.token))
    assert missing.status_code == 404


def test_a_ticket_is_written_with_its_screens_and_gets_them(
    api: Api, spec: Path, projects_dir: Path
) -> None:
    api.add()
    plain = (api.tickets / "T01-one.md").read_text("utf-8")
    assert "screens" not in plain and "ui_shell" not in plain
    api.add(screens=["books"])
    named = (api.tickets / "T02-one.md").read_text("utf-8")
    line = next(line for line in named.splitlines(True) if line.startswith("screens:"))
    start = named.index(line)
    added = named[start : named.index("---\n", start)]
    assert "books" in added
    assert named.replace(added, "").replace("T02", "T01") == plain
    assert api.add(ui_shell=True)["meta"]["ui_shell"] is True

    project = load_project("demo", projects_dir=projects_dir)

    def gets(ticket_id: str) -> Any:
        ticket = load_ticket("demo", ticket_id, projects_dir=projects_dir)
        return ticket_ui(project, projects_dir, ticket)[0]

    assert gets("T01") is None
    assert "Header and navigation." in gets("T02").shared
    [(file, text)] = gets("T02").screens
    assert file == BOOKS and "A table of books." in text
    assert "Header and navigation." in gets("T03").shared and gets("T03").screens == ()


def test_an_unknown_screen_writes_nothing(api: Api, spec: Path) -> None:
    assert api.refused(screens=["bookz"]) == ("screens", UNKNOWN)
    long = api.refused(screens=["x" * 200 + "\n"])[1]
    assert long.startswith("'" + "x" * 79 + "…' is not") and "\n" not in long
    batch = [{**NEW, "ref": "D1", "screens": ["books"]}, {**NEW, "ref": "D2", "screens": ["bookz"]}]
    url = f"{BASE}/tickets/batch"
    answer = api.client.post(url, json={"tickets": batch}, headers=auth(api.token))
    error = answer.json()["error"]
    assert (answer.status_code, error["field"]) == (422, "tickets.1.screens")
    assert error["message"] == UNKNOWN and list(api.tickets.iterdir()) == []
    batch[1]["screens"] = ["book-detail"]
    answer = api.client.post(url, json={"tickets": batch}, headers=auth(api.token))
    assert [t["meta"]["screens"] for t in answer.json()["tickets"]] == [["books"], ["book-detail"]]


def test_without_a_spec_or_with_it_turned_off(api: Api, git_repo: Path, projects_dir: Path) -> None:
    assert api.screens() == ([], "This project has no UI spec")
    assert api.refused(screens=["books"]) == ("screens", NO_SPEC)
    field, message = api.refused(ui_shell=True)
    assert field == "ui_shell"
    assert message == "This project has no UI spec, so a ticket can't change the app shell"
    assert api.add()["id"] == "T01"
    settings = load_project("demo", projects_dir=projects_dir)
    settings.context.ui_spec = False
    save_project(settings, projects_dir=projects_dir)
    assert api.screens() == ([], "The UI spec is turned off in the project's settings")
    assert api.refused(ui_shell=True)[1].startswith("The UI spec is turned off")
    assert api.add()["id"] == "T02"


def test_a_broken_file_costs_only_its_screen(api: Api, spec: Path) -> None:
    text = (spec / BOOKS).read_text("utf-8")
    commit_file(spec, BOOKS, text.replace("status: existing", "status: odd"), "broken")
    assert api.screens() == (["book-detail"], None)
    assert api.refused(screens=["books"])[0] == "screens"
    assert api.add(screens=["book-detail"])["id"] == "T01"

    text = (spec / SPEC_FILE).read_text("utf-8")
    commit_file(spec, SPEC_FILE, text.replace("status: existing", "status: odd"), "broken")
    found = api.client.get(f"{BASE}/ui-screens", headers=auth(api.token)).json()
    assert found["screens"] == [] and found["reason"]["code"] == "unreadable"
    assert found["reason"]["message"].startswith("The UI spec can't be read: Shell, line")
    assert api.refused(screens=["book-detail"])[1].startswith("The UI spec can't be read")


def test_a_worktree_changes_nothing(api: Api, spec: Path) -> None:
    run_git(spec, "checkout", "--quiet", "-b", "feat/T01-x")
    run_git(spec, "rm", "--quiet", "-r", "docs/ui")
    run_git(spec, "commit", "--quiet", "-m", "gone")
    assert api.screens() == (["books", "book-detail"], None)


def test_a_waiting_plan_decides_until_it_is_approved(
    api: Api, spec: Path, workspace: Path, projects_dir: Path
) -> None:
    file = write_ticket(workspace, "T01", "")
    file.write_text(file.read_text("utf-8").replace("status: ready", "status: draft"), "utf-8")
    (workspace / PLAN_FILE).parent.mkdir(exist_ok=True)
    # A plan made without a UI spec leaves the committed one in charge.
    (workspace / PLAN_FILE).write_text(json.dumps({"tickets": {}}), encoding="utf-8")
    (workspace / "UI.md").write_text(UI_SPEC, encoding="utf-8")
    assert api.screens() == (["books", "book-detail"], None)
    plan = json.dumps({"tickets": {}, "ui_spec": {"done": []}})
    (workspace / PLAN_FILE).write_text(plan, encoding="utf-8")
    assert api.screens() == (["home"], None)
    assert api.refused(screens=["books"])[0] == "screens"
    added = api.add(screens=["home"])
    assert (added["id"], added["meta"]["status"]) == ("T02", "draft")

    (workspace / "UI.md").write_text("## Shell\nodd\n", encoding="utf-8")
    assert (api.screens()[1] or "").startswith("The UI spec can't be read: ")
    (workspace / "UI.md").write_text(UI_SPEC, encoding="utf-8")

    approve_plan("demo", projects_dir=projects_dir)
    (workspace / "UI.md").unlink()
    assert api.screens() == (["home"], None)


def test_editing_checks_only_what_changed(api: Api, spec: Path, workspace: Path) -> None:
    file = write_ticket(workspace, "T01", "")
    text = file.read_text("utf-8")
    fields = "estimate_h: 1\nscreens: [gone]\nui_shell: true\n"
    file.write_text(text.replace("estimate_h: 1\n", fields), encoding="utf-8")

    def put(**meta: object) -> Any:
        return edit(api.client, api.token, "T01", **meta)

    assert put(title="New")["status"] == 200
    before = file.read_text("utf-8")
    error = put(screens=["bookz"])["error"]
    assert (error["field"], error["message"]) == ("meta.screens", UNKNOWN)
    assert file.read_text("utf-8") == before
    assert put(screens=["books"])["status"] == 200
    assert put(screens=[], ui_shell=False)["status"] == 200
    ticket = load_ticket("demo", "T01", projects_dir=workspace.parent)
    settings = load_project("demo", projects_dir=workspace.parent)
    assert ticket_ui(settings, workspace.parent, ticket) == (None, ())

    run_git(spec, "rm", "--quiet", "-r", "docs/ui")
    run_git(spec, "commit", "--quiet", "-m", "gone")
    assert put(ui_shell=True)["error"]["field"] == "meta.ui_shell"


def test_the_cli_names_screens(spec: Path, workspace: Path, projects_dir: Path) -> None:
    args = ["tickets", "new", "demo", "--title", "One", "--done-when", "ok"]
    more = ["--screen", "books", "--screen", "book-detail", "--ui-shell"]
    result = CliRunner().invoke(app, [*args, *more])
    assert result.exit_code == 0, result.output
    meta = load_ticket("demo", "T01", projects_dir=projects_dir).meta
    assert (meta.screens, meta.ui_shell) == (["books", "book-detail"], True)
    refused = CliRunner().invoke(app, [*args, "--screen", "bookz"])
    assert (refused.exit_code, refused.stderr) == (1, f"error: screens: {UNKNOWN}\n")
    assert len(list((workspace / "tickets").iterdir())) == 1

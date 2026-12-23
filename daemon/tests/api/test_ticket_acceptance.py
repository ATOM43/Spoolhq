"""The ticket endpoints show acceptance cases: a count in the list, the file in the detail."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.api.test_tickets import auth, write_ticket
from tests.conftest import run_git

pytestmark = pytest.mark.usefixtures("git_identity")

CASES = """\
ticket: T01
cases:
- name: items
  item: 1
  http: {method: GET, path: /api/items, status: 200}
- name: cli
  item: 1
  command: {argv: [just, cli], stdout: rev1}
"""


def commit_cases(repo: Path, ticket_id: str, text: str) -> None:
    folder = repo / "tests" / "acceptance"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{ticket_id}.yaml").write_text(text, encoding="utf-8")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", f"spool: {ticket_id} cases")


def test_the_list_counts_each_tickets_cases(
    client: TestClient, token: str, workspace: Path, git_repo: Path
) -> None:
    for ticket_id in ("T01", "T02", "T03"):
        write_ticket(workspace, ticket_id, "")
    commit_cases(git_repo, "T01", CASES)
    commit_cases(git_repo, "T03", "not: [valid")
    tickets = client.get("/api/projects/demo/tickets", headers=auth(token)).json()["tickets"]
    assert {t["id"]: t["acceptance_cases"] for t in tickets} == {"T01": 2, "T02": None, "T03": None}


def test_the_detail_shows_the_file_on_main_or_why_it_is_invalid(
    client: TestClient, token: str, workspace: Path, git_repo: Path
) -> None:
    write_ticket(workspace, "T01", "")
    write_ticket(workspace, "T02", "")
    none = client.get("/api/projects/demo/tickets/T01", headers=auth(token)).json()
    assert none["acceptance"] is None
    commit_cases(git_repo, "T01", CASES)
    commit_cases(git_repo, "T02", "ticket: T09\ncases: []\n")
    found = client.get("/api/projects/demo/tickets/T01", headers=auth(token)).json()
    assert found["acceptance"] == {
        "path": "tests/acceptance/T01.yaml",
        "text": CASES,
        "cases": 2,
        "error": None,
        "declined": [],
        "withdrawn": [  # hand-written: only what can never pass here
            {"case": "items", "item": 1, "reason": "no start command, so no http case can run"},
            {
                "case": "cli",
                "item": 1,
                "reason": "`just cli` is not one of the project's commands"
                " (`just lint`, `just test`)",
            },
        ],
    }
    broken = client.get("/api/projects/demo/tickets/T02", headers=auth(token)).json()
    assert broken["acceptance"]["error"] == "the file is for T09, not T02"


def test_the_detail_lists_the_declined_items(
    client: TestClient, token: str, workspace: Path, git_repo: Path
) -> None:
    write_ticket(workspace, "T01", "")
    commit_cases(git_repo, "T01", "ticket: T01\ncases: []\ndeclined: [{item: 2, reason: no API}]\n")
    found = client.get("/api/projects/demo/tickets/T01", headers=auth(token)).json()
    assert found["acceptance"]["cases"] == 0
    assert found["acceptance"]["declined"] == [{"item": 2, "reason": "no API"}]

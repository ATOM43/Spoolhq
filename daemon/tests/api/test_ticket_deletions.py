"""``allow_deletions`` through the ticket routes: over-broad globs refused on the
field, anchored ones saved, and a warning for a glob that matches no repo file."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.api.test_tickets import add, edit, write_ticket
from tests.conftest import run_git


def test_put_refuses_a_bare_star(client: TestClient, token: str, workspace: Path) -> None:
    write_ticket(workspace, "T01", "")
    answer = edit(client, token, "T01", allow_deletions=["*"])
    assert answer["status"] == 422
    assert (answer["error"]["code"], answer["error"]["field"]) == (  # type: ignore[index]
        "validation_error",
        "meta.allow_deletions",
    )


@pytest.mark.parametrize(
    ("glob", "message"),
    [
        ("**", "'**' has no directory"),
        ("*.py", "'*.py' has no directory"),
        ("test_*.py", "'test_*.py' has no directory"),
    ],
)
def test_put_refuses_unanchored_globs(
    client: TestClient, token: str, workspace: Path, glob: str, message: str
) -> None:
    file = write_ticket(workspace, "T01", "")
    before = file.read_bytes()
    answer = edit(client, token, "T01", allow_deletions=[glob])
    error = answer["error"]
    assert isinstance(error, dict)
    assert (answer["status"], error["code"], error["field"]) == (
        422,
        "validation_error",
        "meta.allow_deletions",
    )
    assert message in error["message"]
    assert file.read_bytes() == before


def test_put_saves_anchored_globs_and_warns_about_one_matching_nothing(
    client: TestClient, token: str, workspace: Path, git_repo: Path
) -> None:
    (git_repo / "backend" / "tests").mkdir(parents=True)
    (git_repo / "backend" / "tests" / "test_items.py").write_text("", encoding="utf-8")
    run_git(git_repo, "add", ".")
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    run_git(git_repo, *identity, "commit", "-qm", "x")
    file = write_ticket(workspace, "T01", "")
    globs = ["backend/tests/test_items*.py", "backend/tests/items/**"]
    answer = edit(client, token, "T01", allow_deletions=globs)
    assert answer["status"] == 200, answer
    assert answer["meta"]["allow_deletions"] == globs  # type: ignore[index]
    assert answer["warnings"] == [
        "allow_deletions: 'backend/tests/items/**' matches no file in the repo yet"
    ]
    assert "allow_deletions:" in file.read_text(encoding="utf-8")


def test_a_new_ticket_writes_the_field_only_when_given(
    client: TestClient, token: str, workspace: Path
) -> None:
    status, plain, _ = add(client, token)
    assert (status, plain["warnings"]) == (201, [])
    assert "allow_deletions" not in (workspace / "tickets" / str(plain["file_name"])).read_text(
        encoding="utf-8"
    )
    status, ticket, _ = add(client, token, allow_deletions=["backend/tests/test_items*.py"])
    assert status == 201
    assert ticket["warnings"] == [
        "allow_deletions: 'backend/tests/test_items*.py' matches no file in the repo yet"
    ]
    text = (workspace / "tickets" / str(ticket["file_name"])).read_text(encoding="utf-8")
    assert "allow_deletions: [backend/tests/test_items*.py]\n" in text


def test_a_new_ticket_with_a_broad_glob_is_refused(
    client: TestClient, token: str, workspace: Path
) -> None:
    status, answer, _ = add(client, token, allow_deletions=["*.py"])
    error = answer["error"]
    assert isinstance(error, dict)
    assert (status, error["code"], error["field"]) == (422, "validation_error", "allow_deletions")
    assert list((workspace / "tickets").iterdir()) == []

"""``screens`` and ``ui_shell`` (T104) survive every way of saving a ticket."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spoolhq.cli import app
from tests.api.test_tickets import edit, write_ticket

FIELDS = "screens: [demands, revisions]  # mine\nui_shell: true\n"


def set_fields(file: Path) -> str:
    text = file.read_text("utf-8").replace("estimate_h: 1\n", f"estimate_h: 1\n{FIELDS}")
    file.write_text(text, encoding="utf-8")
    return text


def test_a_new_title_from_the_app_keeps_them(
    client: TestClient, token: str, workspace: Path
) -> None:
    file = write_ticket(workspace, "T01", "")
    text = set_fields(file)
    answer = edit(client, token, "T01", title="New")
    assert answer["status"] == 200
    assert answer["meta"]["screens"] == ["demands", "revisions"]  # type: ignore[index]
    assert answer["meta"]["ui_shell"] is True  # type: ignore[index]
    assert file.read_text("utf-8") == text.replace("title: Ticket T01", "title: New")


def test_a_file_without_them_does_not_get_them(
    client: TestClient, token: str, workspace: Path
) -> None:
    file = write_ticket(workspace, "T01", "")
    before = file.read_text("utf-8")
    assert edit(client, token, "T01")["meta"]["screens"] == []  # type: ignore[index]
    assert file.read_text("utf-8") == before
    edit(client, token, "T01", title="New")
    assert file.read_text("utf-8") == before.replace("title: Ticket T01", "title: New")


def test_the_cli_keeps_them(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = write_ticket(workspace, "T01", "")
    text = set_fields(file)
    script = tmp_path / "editor.py"
    script.write_text(
        "import pathlib, sys\np = pathlib.Path(sys.argv[1])\n"
        "p.write_bytes(p.read_bytes().replace(b'title: Ticket T01', b'title: New'))\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", f'"{sys.executable}" "{script}"')
    cli = CliRunner()
    assert cli.invoke(app, ["tickets", "edit", "demo", "T01"]).exit_code == 0
    assert cli.invoke(app, ["tickets", "set-status", "demo", "T01", "draft"]).exit_code == 0
    expected = text.replace("title: Ticket T01", "title: New")
    assert file.read_text("utf-8") == expected.replace("status: ready", "status: draft")

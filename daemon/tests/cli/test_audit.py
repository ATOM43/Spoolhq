"""``spool audit run|show``, through the daemon."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from click.testing import Result
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.cli import audit as audit_cli
from spoolhq.cli.client import ApiClient
from tests.api.test_audit import api, commands  # noqa: F401 - fixtures
from tests.conftest import commit_file, fake_tool_cmd, run_git
from tests.services.audit.conftest import AWS, reader, said

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def daemon(api: TestClient, token: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:  # noqa: F811
    def forward(request: httpx.Request) -> httpx.Response:
        answer = api.request(
            request.method, request.url.path, content=request.content, headers=request.headers
        )
        return httpx.Response(
            answer.status_code,
            content=answer.content,
            headers={"ETag": answer.headers.get("ETag", "")},
        )

    def connect(*_: Any, **__: Any) -> ApiClient:
        return ApiClient(str(api.base_url), token, transport=httpx.MockTransport(forward))

    monkeypatch.setattr(ApiClient, "from_settings", connect)
    monkeypatch.setattr(audit_cli, "POLL_S", 0.02)
    yield


def spool(*args: str) -> Result:
    return CliRunner().invoke(app, ["audit", *args])


def test_run_and_show(git_repo: Path) -> None:
    none = spool("show", "demo")
    assert none.exit_code == 1 and "spool audit run demo" in none.output
    ran = spool("run", "demo", "--measure-only")
    assert ran.exit_code == 0, ran.output
    assert ran.stderr.splitlines() == [f"{text}…" for text in audit_cli.STEPS.values()]
    assert "cycles    not measured: no code map on this system yet" in ran.stdout
    assert "2 findings, worst first\n  b3bd74f3e798  app.py:1: Possible secret (AWS" in ran.stdout
    assert AWS not in ran.output and "Since audit" not in ran.stdout

    commit_file(git_repo, "app.py", "k = 1\n" * 600, "longer, and without the secret")
    again = spool("run", "demo", "--measure-only")
    assert "lines 600 (before 1)" in again.stdout
    assert "  new  app.py: 600 lines, over the limit of 500" in again.stdout
    assert "Since audit 1: 1 new, 1 gone, 1 left, 0 not looked at" in again.stdout
    assert "gone  app.py:1: Possible secret" in again.stdout
    assert spool("show", "demo").stdout == again.stdout
    data = json.loads(spool("show", "demo", "--json").stdout)
    assert data["report"]["number"] == 2 and data["comparison"]["number"] == 1


def test_at_most_thirty_and_then_all(git_repo: Path) -> None:
    for number in range(40):
        (git_repo / f"long{number:02}.py").write_text("x\n" * 600, encoding="utf-8", newline="\n")
    run_git(git_repo, "add", "--all")
    run_git(git_repo, "commit", "--quiet", "-m", "many")
    short = spool("run", "demo", "--measure-only").stdout
    assert "42 findings" in short and "and 12 more: spool audit show --all" in short
    whole = spool("show", "demo", "--all").stdout
    assert "more: spool" not in whole and "long39.py" in whole


def test_an_install_that_fails_still_exits_with_0(projects_dir: Path) -> None:
    commands(projects_dir, install=fake_tool_cmd("lint-error"))
    ran = spool("run", "demo", "--measure-only")
    assert ran.exit_code == 0 and "failed with exit code 1" in ran.stdout


def test_ctrl_c_cancels(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    def interrupt(_: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("spoolhq.cli.audit.time", type("Time", (), {"sleep": interrupt}))
    stopped = spool("run", "demo", "--measure-only")
    assert stopped.exit_code == 1 and "cancelled" in stopped.output
    job = api.get("/api/projects/demo/audit").json()["job"]
    assert job["state"] in ("cancelled", "succeeded")


def test_no_structure_yet() -> None:
    assert "No audit proposed" in spool("target", "demo").output
    assert "none to confirm" in spool("target", "demo", "--confirm").output


def test_errors_are_told() -> None:
    for command in ("run", "show"):
        refused = spool(command, "nobody")
        assert refused.exit_code == 1 and "no project" in refused.output


@pytest.fixture
def read(api: TestClient, tmp_path: Path) -> str:  # noqa: F811
    """An audit that an agent read, with one finding; its id."""
    finding = {"kind": "layers", "severity": "high", "file": "app.py", "line": 1, "quote": "k ="}
    folders = [{"path": "src", "what": "The code"}]
    target = {"keep": False, "summary": "One file.", "folders": folders, "rules": ["a is not b"]}
    answer = said({**finding, "text": "Keys are\x1b[2J here."}, target=target)
    audits: Any = api.app.state.audits  # type: ignore[attr-defined]
    audits._runner = reader(tmp_path, answer)
    ran = spool("run", "demo", "--wish", "Slow")
    assert ran.exit_code == 0 and "\x1b" not in ran.stdout
    assert "What bothers you: Slow" in ran.stdout
    line = next(line for line in ran.stdout.splitlines() if "[layers, high] app.py:1:" in line)
    assert "Structure to aim for (proposed)" in ran.stdout and "src: The code" in ran.stdout
    return line.split()[0]


def test_leaving_out_and_taking_back(read: str) -> None:
    assert spool("leave-out", "demo", read).stdout == "1 left out\n"
    shown = spool("show", "demo").stdout
    assert "2 findings" in shown and shown.index("Left out by you: 1") < shown.index(read)
    unknown = spool("leave-out", "demo", "0" * 12)
    assert unknown.exit_code == 1 and "no finding" in unknown.output
    assert spool("leave-out", "demo", read, "--undo").stdout == "0 left out\n"
    assert "3 findings" in spool("show", "demo").stdout


def test_the_structure(read: str, tmp_path: Path) -> None:
    printed = json.loads(spool("target", "demo").stdout)
    assert printed["rules"] == ["a is not b"]
    assert "is confirmed" in spool("target", "demo", "--confirm").stdout
    path = tmp_path / "target.json"
    path.write_text(json.dumps({**printed, "rules": ["c"]}), encoding="utf-8")
    assert "is confirmed" in spool("target", "demo", "--file", str(path)).stdout
    assert "  - c\n" in spool("show", "demo").stdout
    assert "is open" in spool("target", "demo", "--reopen").stdout
    assert "(yours, not confirmed)" in spool("show", "demo").stdout
    piped = CliRunner().invoke(app, ["audit", "target", "demo", "--file", "-"], input="{")
    assert piped.exit_code == 1 and "can't read the structure" in piped.output
    assert spool("target", "demo", "--confirm", "--reopen").exit_code == 1

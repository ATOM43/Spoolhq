"""``spool context draft|confirm|show``, through the daemon."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from click.testing import Result
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.cli import context as context_cli
from spoolhq.cli.client import ApiClient
from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects.context_state import DESCRIBED
from tests.api.test_context import api, planner  # noqa: F401 - fixtures
from tests.conftest import patch_module, run_git
from tests.services.runloop.test_describing import ANSWER, FEATURE, TOLD, said

COMMIT = "SpoolHQ commits CONTEXT.md to main."


@pytest.fixture(autouse=True)
def daemon(api: TestClient, token: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:  # noqa: F811
    def forward(request: httpx.Request) -> httpx.Response:
        answer = api.request(
            request.method, request.url.path, content=request.content, headers=request.headers
        )
        return httpx.Response(answer.status_code, content=answer.content)

    def connect(*_: Any, **__: Any) -> ApiClient:
        return ApiClient(str(api.base_url), token, transport=httpx.MockTransport(forward))

    monkeypatch.setattr(ApiClient, "from_settings", connect)
    monkeypatch.setattr(context_cli, "POLL_S", 0.02)
    yield


def spool(*args: str, typed: str = "") -> Result:
    return CliRunner().invoke(app, ["context", *args], input=typed)


def test_draft_show_and_confirm(git_repo: Path) -> None:
    shown = spool("show", "demo")
    assert "no text yet" in shown.output and "spool context draft demo" in shown.output
    drafted = spool("draft", "demo")
    assert drafted.exit_code == 0, drafted.output
    assert "Shortened" not in drafted.output and "Left out" not in drafted.output
    assert TOLD in drafted.stdout and "It says goodbye: No code" in drafted.stdout
    assert "getting Graphify…" in drafted.stderr
    assert "spool context confirm demo" in drafted.stderr
    shown = spool("show", "demo")
    assert "not confirmed yet" in shown.output and TOLD in shown.output

    before = run_git(git_repo, "rev-parse", "main")
    refused = spool("confirm", "demo", typed="n\n")
    assert refused.exit_code == 1 and COMMIT in refused.output
    assert "everyone can read it" in refused.output
    assert run_git(git_repo, "rev-parse", "main") == before
    assert spool("confirm", "demo", "--yes").exit_code == 0
    assert run_git(git_repo, "log", "-1", "--format=%s") == "docs: describe the project\n"
    assert "confirmed already" in spool("confirm", "demo").output
    again = spool("draft", "demo")
    assert again.exit_code == 1 and "confirmed already" in again.output

    plan = CliRunner().invoke(app, ["plan", "generate", "demo"])
    assert plan.exit_code == 1 and DESCRIBED in plan.output


def test_the_lines_of_what_was_shortened(planner: FakeRunner, tmp_path: Path) -> None:  # noqa: F811
    what = f"First {'a' * 300}. Second {'b' * 300}."
    planner.transcripts = (
        said(tmp_path / "long.jsonl", {**ANSWER, "features": [{**FEATURE, "what": what}]}),
    )
    beside = (
        f"Shortened to fit, in full:\n  Greet: {what}\n"
        "Couldn't be confirmed in the code:\n  It says goodbye: No code\n"
    )
    assert spool("draft", "demo").stdout.endswith(beside)
    shown = spool("show", "demo").stdout
    assert beside in shown and "Left out" not in shown
    spool("confirm", "demo", "--yes")
    assert "Shortened" not in spool("show", "demo").stdout


def test_the_lines_of_what_was_left_out() -> None:
    feature = {"name": "Lend", "what": "A book."}
    assert context_cli._beside({"shortened": [], "left_out": [feature], "unconfirmed": []}) == [
        "Left out, in full:",
        "  Lend: A book.",
    ]


def test_a_text_of_ones_own_is_only_replaced_when_asked(
    api: TestClient,  # noqa: F811
) -> None:
    etag = api.get("/api/projects/demo/spec").headers["etag"]
    mine = {"content": "# Mine\n"}
    api.put("/api/projects/demo/spec", json=mine, headers={"If-Match": etag})
    assert spool("draft", "demo", typed="n\n").exit_code == 1
    assert api.get("/api/projects/demo/spec").json() == mine
    assert TOLD in spool("draft", "demo", typed="y\n").output


def test_ctrl_c_cancels(
    api: TestClient,  # noqa: F811
    planner: FakeRunner,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planner.stall_s = 60

    def interrupt(_: float) -> None:
        raise KeyboardInterrupt

    patch_module(monkeypatch, context_cli, "time", sleep=interrupt)
    stopped = spool("draft", "demo")
    assert stopped.exit_code == 1 and "cancelled" in stopped.output
    assert api.get("/api/projects/demo/context").json()["job"]["state"] == "cancelled"


def test_a_failed_job(planner: FakeRunner) -> None:  # noqa: F811
    planner.transcripts = ()
    planner._repeat = False
    failed = spool("draft", "demo")
    assert failed.exit_code == 1 and "internal error" in failed.output

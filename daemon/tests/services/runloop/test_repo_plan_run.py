"""A whole run on a project whose plan is in its repository (T136)."""

from pathlib import Path

import pytest

from spoolhq.services.runloop import LocalIntegrator
from spoolhq.services.tickets import load_ticket
from tests.conftest import run_git
from tests.repo_plan import REPO_PLAN_ENV, SPEC, make_repo_project, ticket_text
from tests.services.runloop.conftest import LoopFactory, Transcripts


def test_a_ticket_merges_and_the_plan_in_the_repository_stays(
    repo: Path,
    projects_dir: Path,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(REPO_PLAN_ENV, "1")
    files = {
        "project.yaml": "commands:\n  test: just test\ncontext:\n  ui_spec: false\n",
        "CONTEXT.md": SPEC,
        "tickets/T01-greet.md": ticket_text("T01"),
        "tickets/T02-again.md": ticket_text("T02", depends="T01"),
    }
    workspace = make_repo_project(repo, projects_dir, files, "hello")
    settings = (workspace / "project.yaml").read_bytes()
    plan, old = run_git(repo, "rev-parse", "main:.spoolhq"), run_git(repo, "rev-parse", "main")

    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve", (True,))],
        integrator=LocalIntegrator(),
    )
    loop.start("hello", "T01")
    loop.wait("hello", 30)

    assert load_ticket("hello", "T01", projects_dir=projects_dir).meta.status == "done"
    assert load_ticket("hello", "T02", projects_dir=projects_dir).meta.status == "ready"
    assert run_git(repo, "rev-parse", "main") != old
    assert (repo / "hello.py").is_file()
    assert run_git(repo, "rev-parse", "main:.spoolhq") == plan
    assert run_git(repo, "status", "--porcelain") == ""
    assert (workspace / "project.yaml").read_bytes() == settings
    assert list((workspace / "tickets").iterdir()) == []

"""A project created from a repo with a GitHub origin, with no remote chosen, pushes nothing:
creation through the API's service and ``spool init``, then a ticket merged by ``Delivery``."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.creation import CreateProject, CreationJobs, StackCommands
from spoolhq.services.projects import load_project
from spoolhq.services.runloop import Delivery
from spoolhq.services.tickets import load_ticket
from tests.conftest import GITHUB_URL, fake_tool_cmd, make_github_remote, run_git
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts, write_ticket

PASS = fake_tool_cmd("pass")


@pytest.fixture
def bare(repo: Path, tmp_path: Path) -> Path:
    run_git(repo, "remote", "add", "origin", GITHUB_URL)
    return make_github_remote(repo, tmp_path / "remote.git")


@pytest.fixture(params=["api", "cli"])
def project(
    request: pytest.FixtureRequest, repo: Path, bare: Path, projects_dir: Path, home: Path
) -> Path:
    if request.param == "api":
        jobs = CreationJobs(projects_dir=projects_dir, worktrees_dir=home / "worktrees", home=home)
        commands = StackCommands(install=PASS, lint=PASS, test=PASS)
        body = CreateProject(
            name="demo",
            source="existing",
            repo_path=str(repo),
            commands=commands,
            plan="machine",
        )
        job = jobs.start(body)
        jobs._jobs[job.id][2].join(60)
        assert jobs.get(job.id).state == "succeeded"
    else:
        args = ["init", "demo", "--repo", str(repo), "--plan", "machine"]
        result = CliRunner().invoke(app, [*args, "--install", PASS, "--lint", PASS, "--test", PASS])
        assert result.exit_code == 0, result.output
    write_ticket(projects_dir / "demo", "T01")
    return projects_dir / "demo"


@pytest.mark.integration
def test_a_ticket_merges_locally_and_the_origin_is_untouched(
    project: Path,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    repo: Path,
    bare: Path,
    projects_dir: Path,
) -> None:
    assert load_project("demo", projects_dir=projects_dir).git.remote is None
    refs = run_git(bare, "for-each-ref")
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        integrator=Delivery(clock=clock),
    )
    loop.start("demo", "next")
    loop.wait("demo")
    assert load_ticket("demo", "T01", projects_dir=projects_dir).meta.status == "done"
    assert run_git(repo, "log", "-1", "--format=%s", "main").strip() == "T01: Say hello T01"
    assert run_git(bare, "for-each-ref") == refs

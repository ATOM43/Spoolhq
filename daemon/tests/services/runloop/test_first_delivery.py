"""A new project with a remote: its first commit is on GitHub, so its first ticket is
delivered without a push by hand (T140)."""

from pathlib import Path

import pytest

from spoolhq.services.creation import CreateProject, CreationJobs, StackCommands
from spoolhq.services.planner import approve_plan
from spoolhq.services.runloop import Delivery
from spoolhq.services.tickets import load_ticket
from tests.conftest import GITHUB_URL, fake_tool_cmd, run_git
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts, write_ticket

PASS = fake_tool_cmd("pass")


@pytest.fixture
def bare(tmp_path: Path, isolated_git: None) -> Path:
    path = tmp_path / "remote.git"
    run_git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(path))
    text = f'[url "{path.as_posix()}"]\n\tinsteadOf = {GITHUB_URL}\n'
    (tmp_path / "gitconfig-global").write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture(params=["repository", "machine"])
def project(
    request: pytest.FixtureRequest,
    bare: Path,
    tmp_path: Path,
    projects_dir: Path,
    home: Path,
    git_identity: None,
) -> Path:
    jobs = CreationJobs(projects_dir=projects_dir, worktrees_dir=home / "worktrees", home=home)
    body = CreateProject(
        name="demo",
        source="empty",
        repo_path=str(tmp_path / "new"),
        git_remote=GITHUB_URL,
        commands=StackCommands(install=PASS, lint=PASS, test=PASS),
        plan=request.param,
    )
    assert jobs.wait(jobs.start(body).id, 60).state == "succeeded"
    write_ticket(projects_dir / "demo", "T01", status="draft")
    assert approve_plan("demo", projects_dir=projects_dir) == ("T01",)
    return projects_dir / "demo"


@pytest.mark.integration
def test_the_first_ticket_reaches_the_remote(
    project: Path,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    bare: Path,
    projects_dir: Path,
    tmp_path: Path,
) -> None:
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        integrator=Delivery(clock=clock),
    )
    loop.start("demo", "next")
    loop.wait("demo", 60)
    assert load_ticket("demo", "T01", projects_dir=projects_dir).meta.status == "done"
    assert run_git(bare, "log", "-1", "--format=%s", "main").strip() == "T01: Say hello T01"
    assert run_git(bare, "rev-parse", "main") == run_git(tmp_path / "new", "rev-parse", "main")

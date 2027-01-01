"""Where a new project's plan goes, and its first push: what is committed, what the remote
has, and what is left when a step can't be done (T140)."""

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.creation import CreateProject, CreationError, CreationJobs, Job
from spoolhq.services.creation.request import HAS_COMMITS, HAS_PLAN, NO_PLAN, PLAN_SETS_IT
from spoolhq.services.moving import MoveRefused, move_plan
from spoolhq.services.projects import load_project, open_plan, unconfirmed
from spoolhq.services.projects.open_move import Place
from spoolhq.services.projects.stayed import STAYED_FILE, why_stayed
from spoolhq.services.runs import RunLog
from tests.conftest import (
    GITHUB_URL,
    commit_file,
    fake_tool_cmd,
    push_elsewhere,
    run_git,
    write_hook,
)
from tests.repo_plan import commit_plan, snapshot

pytestmark = [
    pytest.mark.integration,
    pytest.mark.usefixtures("isolated_git", "git_identity", "builtin_fixture"),
]

PASS = {gate: fake_tool_cmd("pass") for gate in ("install", "lint", "test")}
PLAN_COMMIT = "docs: add SpoolHQ's plan"
MAIN = "refs/heads/main"


@pytest.fixture
def bare(tmp_path: Path, isolated_git: None) -> Path:
    """An empty GitHub repository, which every git command of the test reaches."""
    path = tmp_path / "remote.git"
    run_git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(path))
    text = f'[url "{path.as_posix()}"]\n\tinsteadOf = {GITHUB_URL}\n'
    (tmp_path / "gitconfig-global").write_text(text, encoding="utf-8", newline="\n")
    return path


class Creator:
    def __init__(self, projects_dir: Path, home: Path) -> None:
        self.projects_dir = projects_dir
        self.jobs = CreationJobs(
            projects_dir=projects_dir, worktrees_dir=home / "worktrees", home=home
        )

    def __call__(self, repo: Path, source: str, **fields: Any) -> Job:
        body: dict[str, Any] = {"name": "demo", "source": source, "repo_path": str(repo)}
        if source in ("template", "existing"):
            body["commands"] = PASS
        if source == "template":
            body["template"] = "fixture"
        job = self.jobs.start(CreateProject.model_validate({**body, **fields}))
        return self.jobs.wait(job.id, 60)


@pytest.fixture
def create(projects_dir: Path, home: Path) -> Creator:
    return Creator(projects_dir, home)


def subjects(repo: Path, ref: str = "main") -> list[str]:
    return run_git(repo, "log", "--format=%s", ref).splitlines()


def sha(repo: Path) -> str:
    return run_git(repo, "rev-parse", MAIN).strip()


@pytest.mark.parametrize("remote", [False, True], ids=["local", "github"])
@pytest.mark.parametrize("place", ["repository", "machine"])
@pytest.mark.parametrize("source", ["template", "empty", "existing"])
def test_each_source_place_and_remote(
    create: Creator,
    tmp_path: Path,
    projects_dir: Path,
    git_repo: Path,
    bare: Path,
    source: str,
    place: Place,
    remote: bool,
) -> None:
    repo = tmp_path / "new"
    if source == "existing":
        repo = git_repo
        run_git(repo, "push", "--quiet", str(bare), "main")
    before = subjects(repo) if source == "existing" else []
    job = create(repo, source, plan=place, git_remote=GITHUB_URL if remote else None)
    assert job.state == "succeeded", job
    commits = subjects(repo)
    assert (commits[0] == PLAN_COMMIT) == (place == "repository")
    added = (place == "repository") + (source != "existing")
    assert len(commits) == len(before) + added
    assert run_git(repo, "status", "--porcelain") == ""
    if remote:
        assert sha(bare) == sha(repo)
    elif source == "existing":
        assert subjects(bare) == before
    else:
        assert run_git(bare, "for-each-ref") == ""
    plan = open_plan("demo", projects_dir=projects_dir)
    assert (plan.place is not None) == (place == "repository")
    assert unconfirmed("demo", plan) is None  # the user just gave these commands
    assert load_project("demo", projects_dir=projects_dir).git.remote == (
        GITHUB_URL if remote else None
    )


@pytest.mark.parametrize("source", ["template", "empty"])
def test_a_remote_with_commits_is_refused_before_anything_is_made(
    create: Creator, tmp_path: Path, git_repo: Path, bare: Path, source: str
) -> None:
    run_git(git_repo, "push", "--quiet", str(bare), "main")
    before = snapshot(tmp_path)
    with pytest.raises(CreationError) as caught:
        create(tmp_path / "new", source, git_remote=GITHUB_URL)
    assert (caught.value.field, caught.value.message) == ("git_remote", HAS_COMMITS)
    assert snapshot(tmp_path) == before


def test_a_remote_that_isnt_there_is_refused(create: Creator, tmp_path: Path, bare: Path) -> None:
    bare.rename(tmp_path / "gone.git")
    with pytest.raises(CreationError) as caught:
        create(tmp_path / "new", "empty", git_remote=GITHUB_URL)
    assert caught.value.field == "git_remote"
    assert "acme/demo can't be reached. Create it on GitHub first" in caught.value.message
    assert not (tmp_path / "new").exists()


def test_a_refused_first_push_undoes_everything(
    create: Creator, tmp_path: Path, projects_dir: Path, bare: Path
) -> None:
    write_hook(bare, "pre-receive", "exit 1")
    job = create(tmp_path / "new", "empty", git_remote=GITHUB_URL)
    failed = job.steps[3]
    assert (job.state, failed.field) == ("failed", "git_remote")
    assert failed.message == "Couldn't push the initial commit"
    assert job.steps[4].state == "pending"
    assert not (tmp_path / "new").exists() and not projects_dir.exists()
    assert run_git(bare, "for-each-ref") == ""


def test_a_remote_filled_meanwhile_is_never_overwritten(
    create: Creator,
    tmp_path: Path,
    git_repo: Path,
    bare: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from spoolhq.services.creation import request

    monkeypatch.setattr(request, "has_branches", lambda folder, url: False)
    run_git(git_repo, "push", "--quiet", str(bare), "main")
    theirs = sha(bare)
    job = create(tmp_path / "new", "empty", git_remote=GITHUB_URL)
    assert (job.state, job.steps[3].field) == ("failed", "git_remote")
    assert sha(bare) == theirs
    assert not (tmp_path / "new").exists()


def stays(job: Job, projects_dir: Path) -> str:
    """The project is there with its plan on this machine; the reason."""
    last = next(step for step in job.steps if step.name == "plan")
    assert (job.state, last.name, last.state, job.rollback) == (
        "succeeded",
        "plan",
        "skipped",
        None,
    )
    assert open_plan("demo", projects_dir=projects_dir).place is None
    assert load_project("demo", projects_dir=projects_dir).commands
    assert last.message
    return last.message


PROTECTED = 'read old new ref; case "$old" in 0000*) exit 0;; esac; echo "protected branch"; exit 1'


def test_a_branch_protected_after_the_first_commit(
    create: Creator, tmp_path: Path, projects_dir: Path, bare: Path
) -> None:
    write_hook(bare, "pre-receive", PROTECTED)
    repo = tmp_path / "new"
    job = create(repo, "empty", git_remote=GITHUB_URL)
    assert stays(job, projects_dir)
    assert len(subjects(repo)) == 1 and sha(repo) == sha(bare)
    assert run_git(repo, "status", "--porcelain") == ""


def test_an_existing_repo_with_a_protected_branch(
    create: Creator, projects_dir: Path, git_repo: Path, bare: Path
) -> None:
    run_git(git_repo, "push", "--quiet", str(bare), "main")
    write_hook(bare, "pre-receive", PROTECTED)
    before = sha(git_repo)
    assert stays(create(git_repo, "existing", git_remote=GITHUB_URL), projects_dir)
    assert sha(git_repo) == sha(bare) == before


def test_an_existing_repo_ahead_of_its_remote(
    create: Creator, projects_dir: Path, git_repo: Path, bare: Path
) -> None:
    run_git(git_repo, "push", "--quiet", str(bare), "main")
    pushed, mine = sha(git_repo), commit_file(git_repo, "mine.txt", "x\n", "mine")
    assert stays(create(git_repo, "existing", git_remote=GITHUB_URL), projects_dir)
    assert (sha(bare), sha(git_repo)) == (pushed, mine)


def test_an_existing_repo_behind_its_remote_is_brought_up_to_date(
    create: Creator, tmp_path: Path, git_repo: Path, bare: Path
) -> None:
    """``services/moving`` fast-forwards, as for a move from the Settings tab."""
    run_git(git_repo, "push", "--quiet", str(bare), "main")
    push_elsewhere(bare, tmp_path / "mate", "theirs.txt", "theirs")
    job = create(git_repo, "existing", git_remote=GITHUB_URL)
    assert [step.state for step in job.steps][-1] == "passed"
    assert subjects(git_repo) == [PLAN_COMMIT, "theirs", "initial commit"]
    assert sha(git_repo) == sha(bare)


def with_plan_step(create: Creator, step: Callable[[str], None]) -> Creator:
    create.jobs._add_plan = step
    return create


@pytest.mark.parametrize("error", [MoveRefused("not now"), RuntimeError("bug")])
def test_whatever_goes_wrong_in_the_last_step_undoes_nothing(
    create: Creator, tmp_path: Path, projects_dir: Path, error: Exception
) -> None:
    def fail(project: str) -> None:
        raise error

    reason = stays(with_plan_step(create, fail)(tmp_path / "new", "empty"), projects_dir)
    assert reason == ("not now" if isinstance(error, MoveRefused) else "Unexpected error")
    assert why_stayed(projects_dir / "demo") == reason
    with RunLog(projects_dir / "demo", daemon_instance="test") as log:
        move_plan("demo", "repository", projects_dir=projects_dir, run_log=log)
    assert open_plan("demo", projects_dir=projects_dir).place is not None
    assert not (projects_dir / "demo" / STAYED_FILE).exists()


@pytest.mark.parametrize("place", ["repository", "machine"])
def test_uncommitted_changes_are_kept_as_the_reason(
    create: Creator, projects_dir: Path, git_repo: Path, place: Place
) -> None:
    (git_repo / "mine.txt").write_text("x\n", encoding="utf-8", newline="\n")
    job = create(git_repo, "existing", plan=place)
    wanted = place == "repository"
    if wanted:
        assert "uncommitted changes" in stays(job, projects_dir)
    workspace = projects_dir / "demo"
    assert why_stayed(workspace) == ("the repository had uncommitted changes." if wanted else None)
    assert "stayed" not in (workspace / "project.yaml").read_text(encoding="utf-8")
    assert run_git(git_repo, "status", "--porcelain").split() == ["??", "mine.txt"]


def test_a_reason_that_cant_be_written_costs_only_the_line(
    create: Creator, tmp_path: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spoolhq.services.creation import job as creation_job

    def refuse(project: str) -> None:
        raise MoveRefused("not now")

    def full(run_data: Path, reason: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(creation_job, "keep_stayed", full)
    assert stays(with_plan_step(create, refuse)(tmp_path / "new", "empty"), projects_dir)
    assert why_stayed(projects_dir / "demo") is None


def test_a_cancel_during_the_last_step_changes_nothing(
    create: Creator, tmp_path: Path, projects_dir: Path
) -> None:
    started, go_on = threading.Event(), threading.Event()

    def slow(project: str) -> None:
        started.set()
        assert go_on.wait(30)

    jobs = with_plan_step(create, slow).jobs
    request = CreateProject(name="demo", source="empty", repo_path=str(tmp_path / "new"))
    job_id = jobs.start(request).id
    assert started.wait(30)
    assert jobs.get(job_id).can_cancel is False
    threading.Timer(0.2, go_on.set).start()
    assert jobs.cancel(job_id).state == "succeeded"
    assert (projects_dir / "demo").is_dir() and (tmp_path / "new").is_dir()


def test_a_cancel_just_before_the_last_step_undoes_everything(
    create: Creator, tmp_path: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spoolhq.services.creation import Runner

    commit = Runner._commit

    def cancelled(self: Runner) -> bool:
        done = commit(self)
        self.cancel.set()
        return done

    monkeypatch.setattr(Runner, "_commit", cancelled)
    job = create(tmp_path / "new", "empty")
    assert job.state == "cancelled"
    assert not (tmp_path / "new").exists() and not projects_dir.exists()


def refused(create: Creator, repo: Path, source: str, **fields: Any) -> tuple[str, str]:
    with pytest.raises(CreationError) as caught:
        create(repo, source, **fields)
    return caught.value.field, caught.value.message


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("template", "fixture"),
        ("merge_preset", "direct_unless_risky"),
        ("plan", "repository"),
        ("commands.test", "just test"),
    ],
)
def test_a_plan_takes_nothing_it_sets_itself(
    create: Creator, git_repo: Path, field: str, value: str
) -> None:
    commit_plan(git_repo, {"project.yaml": "commands: {}\n"})
    name, _, gate = field.partition(".")
    fields = {name: {gate: value} if gate else value}
    assert refused(create, git_repo, "plan", **fields) == (field, PLAN_SETS_IT)


def test_the_two_kinds_of_repository_arent_mixed_up(
    create: Creator, git_repo: Path, projects_dir: Path
) -> None:
    assert refused(create, git_repo, "plan") == ("repo_path", NO_PLAN)
    commit_plan(git_repo, {"project.yaml": "commands: {}\n"})
    assert refused(create, git_repo, "existing") == ("repo_path", HAS_PLAN)
    assert not projects_dir.exists()


def test_a_subfolder_is_refused_with_its_repository(create: Creator, git_repo: Path) -> None:
    commit_file(git_repo, "src/a.py", "", "code")
    field, message = refused(create, git_repo / "src", "existing")
    assert (field, str(git_repo.resolve()) in message) == ("repo_path", True)


def test_a_plan_with_a_problem_creates_nothing(
    create: Creator, git_repo: Path, projects_dir: Path
) -> None:
    commit_plan(git_repo, {"project.yaml": "agents: {}\n"})
    job = create(git_repo, "plan")
    assert (job.state, job.steps[0].field) == ("failed", "repo_path")
    assert "agents: belongs only on this machine" in (job.steps[0].output or "")
    assert not projects_dir.exists()

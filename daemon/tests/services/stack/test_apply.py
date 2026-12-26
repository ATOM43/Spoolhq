"""Applying a chosen template with the plan's approval: all of it, or nothing."""

import hashlib
import json
import os
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

import spoolhq
from spoolhq.services.agents import FakeRunner
from spoolhq.services.creation import CreateProject, CreationJobs
from spoolhq.services.planner import (
    PlannerError,
    approve_plan,
    generate_plan,
    plan_overview,
)
from spoolhq.services.projects import ProjectError, load_project, save_project
from spoolhq.services.stack import STACK_FILE, StackError, apply, ensure_stack
from spoolhq.services.tickets import list_tickets
from tests.conftest import (
    DASHBOARD_PLAN,
    PNG,
    REFERENCES,
    UI_SPEC,
    commit_file,
    run_git,
    stack_transcript,
)

CHANGED = "changed since the plan was made. Generate the plan again"


def snapshot(*roots: Path) -> dict[str, str]:
    """Every file's hash, links by target; without git's own files."""
    found: dict[str, str] = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            if ".git" in path.relative_to(root).parts or path.name.endswith(".lock"):
                continue
            if path.is_symlink():
                found[str(path)] = f"-> {os.readlink(path)}"
            elif path.is_file():
                found[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                found[str(path)] = "folder"
    return found


def git_state(repo: Path) -> tuple[str, str, str]:
    status = run_git(repo, "status", "--porcelain", "--untracked-files=all")
    return run_git(repo, "rev-parse", "main"), status, run_git(repo, "ls-files", "-s")


@pytest.fixture
def plan(
    empty_project: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> Callable[..., None]:
    """Plans ``demo`` with a chosen template, checking that this changes only the workspace."""

    def run(planner: FakeRunner | None = None) -> None:
        repo = load_project("demo", projects_dir=projects_dir).repo_path
        before = snapshot(repo), git_state(repo), (empty_project / "project.yaml").read_bytes()
        step = ensure_stack(
            load_project("demo", projects_dir=projects_dir),
            FakeRunner(stack_transcript(tmp_path / "stack.jsonl")),
            projects_dir=projects_dir,
            home=home,
            cancel=threading.Event(),
        )
        assert step.stack is not None
        planner = planner or FakeRunner(DASHBOARD_PLAN)
        result = generate_plan(
            "demo",
            planner,
            projects_dir=projects_dir,
            home=home,
            cancel=threading.Event(),
            stack=step.stack,
        )
        assert result.error is None, result.error
        prompt = planner.calls[0][0]
        assert "SpoolHQ puts it into the repository before the first ticket" in prompt
        assert "already been applied" not in prompt and "## The chosen template" in prompt
        after = snapshot(repo), git_state(repo), (empty_project / "project.yaml").read_bytes()
        assert after == before

    return run


def statuses(projects_dir: Path) -> set[str]:
    return {t.meta.status for t in list_tickets("demo", projects_dir=projects_dir).tickets}


@pytest.mark.integration
@pytest.mark.usefixtures("git_identity")
def test_approval_makes_the_project_the_creation_job_makes(
    plan: Callable[[], None],
    empty_project: Path,
    git_repo: Path,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
) -> None:
    plan()
    overview = plan_overview("demo", projects_dir=projects_dir)
    assert overview.problems == () and overview.stack is not None
    assert len(approve_plan("demo", projects_dir=projects_dir)) == 18

    jobs = CreationJobs(projects_dir=projects_dir, worktrees_dir=home / "worktrees", home=home)
    commands = overview.stack.contract.commands
    request = CreateProject.model_validate(
        {
            "name": "other",
            "source": "template",
            "template": "fixture",
            "repo_path": str(tmp_path / "other"),
            "commands": {gate: getattr(commands, gate) for gate in ("install", "lint", "test")},
        }
    )
    assert jobs.wait(jobs.start(request).id, 60).state == "succeeded"
    mine, made = (load_project(name, projects_dir=projects_dir) for name in ("demo", "other"))
    assert mine.template == made.template
    assert mine.commands == made.commands
    assert mine.gates.model_dump() == made.gates.model_dump()
    description = (projects_dir / "other" / "TEMPLATE.md").read_bytes()
    assert (empty_project / "TEMPLATE.md").read_bytes() == description

    log = run_git(git_repo, "log", "--format=%s", "main").splitlines()
    assert log == [f"chore: generate from fixture {spoolhq.__version__}", "initial commit"]
    assert run_git(git_repo, "ls-files") == run_git(tmp_path / "other", "ls-files")
    assert run_git(git_repo, "status", "--porcelain") == ""
    assert statuses(projects_dir) == {"ready"}
    assert not (empty_project / STACK_FILE).exists()
    assert plan_overview("demo", projects_dir=projects_dir).stack is None


@pytest.mark.usefixtures("git_identity")
def test_the_users_files_stay(plan: Callable[[], None], git_repo: Path, projects_dir: Path) -> None:
    commit_file(git_repo, "README.md", "Mine\n", "readme")
    commit_file(git_repo, ".gitignore", "secret.txt\n*.log", "ignore")
    docs = git_repo / "docs"
    docs.mkdir()
    (docs / "staged.txt").write_bytes(b"1")
    run_git(git_repo, "add", "docs")
    (docs / "new.txt").write_bytes(b"2")
    plan()
    approve_plan("demo", projects_dir=projects_dir)
    assert (git_repo / "README.md").read_text(encoding="utf-8") == "Mine\n"
    ignore = (git_repo / ".gitignore").read_text(encoding="utf-8")
    assert ignore == "secret.txt\n*.log\n.venv/\n"
    status = run_git(git_repo, "status", "--porcelain", "--untracked-files=all").splitlines()
    assert status == ["A  docs/staged.txt", "?? docs/new.txt"]
    assert (docs / "staged.txt").read_bytes() == b"1"
    changed = run_git(git_repo, "show", "--format=", "--name-only", "main").split()
    assert changed == [".copier-answers.yml", ".gitignore", "app/core/main.py"]


@pytest.fixture
def with_ui(empty_project: Path, git_repo: Path, projects_dir: Path) -> Callable[[], None]:
    """Gives the drafts of ``demo`` a UI spec, and the repository an uncommitted screenshot."""

    def add() -> None:
        settings = load_project("demo", projects_dir=projects_dir)
        settings.context.ui_spec = True
        save_project(settings, projects_dir=projects_dir)
        (empty_project / "UI.md").write_text(UI_SPEC, encoding="utf-8")
        record = empty_project / ".spoolhq" / "plan.json"
        data = json.loads(record.read_text(encoding="utf-8"))
        record.write_text(json.dumps({**data, "ui_spec": {"done": []}}), encoding="utf-8")
        image = git_repo / REFERENCES / "new.png"
        image.parent.mkdir(parents=True)
        image.write_bytes(PNG)

    return add


@pytest.mark.usefixtures("git_identity")
def test_screenshots_then_the_ui_spec_come_before_the_template(
    plan: Callable[[], None], with_ui: Callable[[], None], git_repo: Path, projects_dir: Path
) -> None:
    plan()
    with_ui()
    approve_plan("demo", projects_dir=projects_dir)
    assert run_git(git_repo, "log", "--format=%s", "main").splitlines() == [
        f"chore: generate from fixture {spoolhq.__version__}",
        "docs: UI spec for the approved plan",
        "docs: add UI reference images",
        "initial commit",
    ]
    assert run_git(git_repo, "status", "--porcelain") == ""
    assert statuses(projects_dir) == {"ready"}


@pytest.mark.usefixtures("git_identity")
def test_a_template_that_fails_leaves_the_ui_spec_committed(
    plan: Callable[[], None],
    with_ui: Callable[[], None],
    git_repo: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan()
    with_ui()

    def fail(*_args: object, **_kwargs: object) -> None:
        raise ProjectError("disk full")

    with monkeypatch.context() as patched:
        patched.setattr(apply, "save_project", fail)
        message = "cannot apply fixture; nothing changed: disk full. The UI spec is already commit"
        with pytest.raises(PlannerError, match=message):
            approve_plan("demo", projects_dir=projects_dir)
    assert run_git(git_repo, "rev-list", "--count", "main").strip() == "3"
    assert statuses(projects_dir) == {"draft"}
    approve_plan("demo", projects_dir=projects_dir)
    assert run_git(git_repo, "rev-list", "--count", "main").strip() == "4"


@pytest.mark.usefixtures("git_identity")
def test_files_the_users_rules_ignore_are_committed(
    plan: Callable[[], None], git_repo: Path, projects_dir: Path
) -> None:
    commit_file(git_repo, ".gitignore", "app/\n", "ignore")
    plan()
    approve_plan("demo", projects_dir=projects_dir)
    assert "app/core/main.py" in run_git(git_repo, "ls-files").split()


def untracked(repo: Path) -> None:
    (repo / "app" / "core").mkdir(parents=True)
    (repo / "app" / "core" / "main.py").write_text("mine\n", encoding="utf-8")


def untracked_ignore(repo: Path) -> None:
    (repo / ".gitignore").write_text("mine\n", encoding="utf-8")


def edited_ignore(repo: Path) -> None:
    commit_file(repo, ".gitignore", "a\n", "ignore")
    (repo / ".gitignore").write_text("a\nb\n", encoding="utf-8")


def file_as_folder(repo: Path) -> None:
    (repo / "app").write_text("mine\n", encoding="utf-8")


def linked_folder(repo: Path) -> None:
    outside = repo.parent / "outside"
    outside.mkdir()
    (repo / "app").symlink_to(outside, target_is_directory=True)


@pytest.mark.usefixtures("git_identity")
@pytest.mark.parametrize(
    ("prepare", "message"),
    [
        (untracked, r"nothing changed: app/core/main.py is in the way"),
        (untracked_ignore, r"nothing changed: \.gitignore is in the way"),
        (edited_ignore, r"nothing changed: \.gitignore has uncommitted changes"),
        (file_as_folder, r"nothing changed: app is in the way"),
        pytest.param(
            linked_folder,
            r"nothing changed: app is a link",
            marks=pytest.mark.skipif(os.name == "nt", reason="needs symlink rights"),
        ),
    ],
)
def test_what_is_in_the_way_is_named(
    plan: Callable[..., None],
    git_repo: Path,
    projects_dir: Path,
    prepare: Callable[[Path], None],
    message: str,
) -> None:
    plan()
    prepare(git_repo)
    before = snapshot(git_repo.parent), git_state(git_repo)
    with pytest.raises(PlannerError, match=message) as refused:
        approve_plan("demo", projects_dir=projects_dir)
    assert (snapshot(git_repo.parent), git_state(git_repo)) == before
    planner = FakeRunner(DASHBOARD_PLAN)
    with pytest.raises(StackError) as again:  # the next plan says the same, before any agent
        plan(planner)
    assert str(again.value) == str(refused.value) and planner.calls == []


def test_a_missing_identity_changes_nothing(
    plan: Callable[[], None], git_repo: Path, projects_dir: Path, isolated_git: None
) -> None:
    (git_repo / "docs").mkdir()
    (git_repo / "docs" / "a.png").write_bytes(b"1")
    run_git(git_repo, "add", "docs")
    plan()
    before = snapshot(git_repo, projects_dir), git_state(git_repo)
    with pytest.raises(PlannerError, match=r"nothing changed: git user\.name/user\.email not set"):
        approve_plan("demo", projects_dir=projects_dir)
    assert (snapshot(git_repo, projects_dir), git_state(git_repo)) == before


@pytest.mark.usefixtures("git_identity")
@pytest.mark.parametrize("step", ["save_project", "write_atomic", "tickets"])
def test_a_late_failure_puts_everything_back(
    plan: Callable[[], None],
    git_repo: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
) -> None:
    commit_file(git_repo, ".gitignore", "mine\n", "ignore")
    plan()
    before = snapshot(git_repo, projects_dir), git_state(git_repo)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise ProjectError("disk full") if step == "save_project" else OSError("disk full")

    if step == "tickets":
        monkeypatch.setattr("spoolhq.services.planner.approval.replace_all", fail)
    else:
        monkeypatch.setattr(apply, step, fail)
    with pytest.raises(PlannerError, match="cannot apply fixture; nothing changed: disk full"):
        approve_plan("demo", projects_dir=projects_dir)
    assert (snapshot(git_repo, projects_dir), git_state(git_repo)) == before
    monkeypatch.undo()


@pytest.mark.usefixtures("git_identity")
def test_what_cant_be_put_back_is_named(
    plan: Callable[[], None], git_repo: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan()

    def fail(*_args: object, **_kwargs: object) -> None:
        commit_file(git_repo, "docs.txt", "x", "someone else's commit")
        raise ProjectError("disk full")

    monkeypatch.setattr(apply, "save_project", fail)
    with pytest.raises(PlannerError, match="couldn't put back main: disk full"):
        approve_plan("demo", projects_dir=projects_dir)
    assert statuses(projects_dir) == {"draft"}


@pytest.mark.usefixtures("git_identity")
@pytest.mark.parametrize("change", ["file", "command", "branch"])
def test_a_project_that_changed_since_the_plan_is_refused(
    plan: Callable[[], None], empty_project: Path, git_repo: Path, projects_dir: Path, change: str
) -> None:
    plan()
    if change == "file":
        commit_file(git_repo, "app.py", "x\n", "code")
    elif change == "branch":
        run_git(git_repo, "switch", "--quiet", "--create", "other")
    else:
        with (empty_project / "project.yaml").open("a", encoding="utf-8") as file:
            file.write("commands:\n  lint: just lint\n")
    [problem] = plan_overview("demo", projects_dir=projects_dir).problems
    assert problem.code == "stack_changed" and problem.message.endswith(CHANGED)
    before = snapshot(git_repo, projects_dir), git_state(git_repo)
    with pytest.raises(PlannerError, match=CHANGED):
        approve_plan("demo", projects_dir=projects_dir)
    assert (snapshot(git_repo, projects_dir), git_state(git_repo)) == before


@pytest.mark.usefixtures("git_identity")
def test_drafts_made_for_another_template_are_refused(
    plan: Callable[[], None], empty_project: Path, projects_dir: Path
) -> None:
    """A re-plan that chose again and then failed leaves the old drafts."""
    plan()
    record = empty_project / ".spoolhq" / "plan.json"
    data = json.loads(record.read_text(encoding="utf-8"))
    record.write_text(json.dumps({**data, "template": "older"}), encoding="utf-8")
    with pytest.raises(PlannerError, match=CHANGED):
        approve_plan("demo", projects_dir=projects_dir)

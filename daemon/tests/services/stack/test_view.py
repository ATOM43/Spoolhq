"""What the planner reads while a template waits: the project as approval will leave it."""

import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.core.daemon_lock import acquire_lock
from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import PlannerError, generate_plan, plan_overview
from spoolhq.services.projects import init_project, load_project
from spoolhq.services.stack import (
    Choice,
    PlannedStack,
    apply_stack,
    planned_stack,
    planner_files,
)
from spoolhq.services.stack.choice import write_choice
from tests.conftest import DASHBOARD_PLAN, commit_file, plan_transcript, run_git

SPEC = "A reading list.\n"
FORM = "frontend/src/features/create-item/ui/CreateItemForm.tsx"
WRONG = "frontend/src/features/item*/**"
RIGHT = "frontend/src/features/create-item/**"


def chosen(template: str, projects_dir: Path) -> PlannedStack:
    choice = Choice(template=template, version="1", reason="It fits", inputs="x")
    return planned_stack(load_project("demo", projects_dir=projects_dir), choice)


@pytest.fixture
def stack(git_repo: Path, projects_dir: Path) -> PlannedStack:
    """``demo``, still empty, with the real ``fastapi-react`` chosen."""
    settings = {"context": {"ui_spec": False}}
    workspace = init_project("demo", git_repo, projects_dir=projects_dir, extra=settings).path
    (workspace / "CONTEXT.md").write_text(SPEC, encoding="utf-8")
    return chosen("fastapi-react", projects_dir)


Plan = Callable[..., Any]


@pytest.fixture
def plan(stack: PlannedStack, projects_dir: Path, home: Path) -> Plan:
    def run(runner: FakeRunner, cancel: threading.Event | None = None) -> Any:
        return generate_plan(
            "demo",
            runner,
            projects_dir=projects_dir,
            home=home,
            cancel=cancel or threading.Event(),
            stack=stack,
        )

    return run


def answer(path: Path, *globs: str, **fields: Any) -> Path:
    ticket = {
        "id": "T01",
        "title": "Books",
        "phase": 0,
        "purpose": "Needed.",
        "estimate_h": 6,
        "scope": ["Do it"],
        "interface": [],
        "done_when": [{"text": "`f(1)` returns 2", "check": "diff"}],
        "allow_deletions": list(globs),
        **fields,
    }
    return plan_transcript(path, {"tickets": [ticket]}, spec=SPEC)


@pytest.mark.usefixtures("git_identity")
def test_the_planner_reads_the_template_and_the_repository_stays(
    plan: Plan, git_repo: Path, planner_views: Path, tmp_path: Path
) -> None:
    seen: list[tuple[bool, int]] = []

    def look(_prompt: str, text: str) -> str:
        folder = runner.calls[-1][1].worktree
        seen.append(((folder / FORM).is_file(), folder.parent.stat().st_mode & 0o777))
        return text

    runner = FakeRunner(answer(tmp_path / "a.jsonl"), render=look)
    head = run_git(git_repo, "rev-parse", "main")
    index = (git_repo / ".git" / "index").read_bytes()
    assert plan(runner).error is None
    [(prompt, policy)] = runner.calls
    [(there, mode)] = seen
    assert there and (os.name == "nt" or mode == 0o700)
    assert policy.read_only and policy.worktree.is_relative_to(planner_views)
    assert "Its files are already in your working directory" in prompt
    assert run_git(git_repo, "status", "--porcelain", "--untracked-files=all") == ""
    assert run_git(git_repo, "rev-parse", "main") == head
    assert (git_repo / ".git" / "index").read_bytes() == index
    assert list(planner_views.iterdir()) == []


def nothing(_repo: Path) -> None:
    pass


def users_files(repo: Path) -> None:
    commit_file(repo, "README.md", "Mine\n", "readme")
    commit_file(repo, ".gitignore", "secret.txt\nfrontend/", "ignore")
    commit_file(repo, "docs/idea.md", "An idea\n", "docs")
    (repo / "docs" / "untracked.md").write_text("later\n", encoding="utf-8")


def staged_deletion(repo: Path) -> None:
    commit_file(repo, "README.md", "Mine\n", "readme")
    run_git(repo, "rm", "--quiet", "README.md")


@pytest.mark.usefixtures("isolated_git", "git_identity")  # no core.autocrlf: bytes are compared
@pytest.mark.parametrize("prepare", [nothing, users_files, staged_deletion])
def test_the_view_is_what_approval_makes(
    stack: PlannedStack, git_repo: Path, projects_dir: Path, prepare: Callable[[Path], None]
) -> None:
    (git_repo / "docs").mkdir()
    prepare(git_repo)
    with planner_files(stack.settings, stack) as files:
        assert files.names is not None
        view = {name: (files.folder / name).read_bytes() for name in files.names}
    if prepare is users_files:
        assert view["README.md"] == b"Mine\n"
        assert view[".gitignore"].startswith(b"secret.txt\nfrontend/\n")
        assert len(view[".gitignore"].splitlines()) > 2
    with apply_stack(stack, projects_dir=projects_dir):
        pass
    tracked = run_git(git_repo, "ls-files").splitlines()
    assert view == {name: (git_repo / name).read_bytes() for name in tracked}


@pytest.mark.usefixtures("git_identity", "symlinks")
def test_no_link_leads_out_of_the_view(stack: PlannedStack, git_repo: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("x", encoding="utf-8")
    docs = git_repo / "docs"
    docs.mkdir()
    commit_file(git_repo, "docs/real.md", "x\n", "docs")
    links = {"in": "real.md", "out": str(outside), "up": "../../outside", "chain": "out"}
    for name, target in links.items():
        (docs / name).symlink_to(target)
    run_git(git_repo, "add", "docs")
    run_git(git_repo, "commit", "--quiet", "-m", "links")
    with planner_files(stack.settings, stack) as files:
        assert sorted(p.name for p in (files.folder / "docs").iterdir() if p.is_symlink()) == ["in"]
    assert [p.name for p in outside.iterdir()] == ["secret"]


@pytest.mark.parametrize("end", ["invalid", "error", "cancel"])
def test_the_view_goes_however_the_planner_ends(
    plan: Plan, planner_views: Path, tmp_path: Path, end: str
) -> None:
    cancel = threading.Event()

    def stop(_prompt: str, text: str) -> str:
        assert len(list(planner_views.iterdir())) == 1
        if end == "error":
            raise RuntimeError("the CLI crashed")
        if end == "cancel":
            cancel.set()
        return text

    runner = FakeRunner(plan_transcript(tmp_path / "a.jsonl", "nothing"), render=stop)
    if end == "error":
        with pytest.raises(RuntimeError, match="crashed"):
            plan(runner, cancel)
    else:
        assert ("cancelled" if end == "cancel" else "invalid") in plan(runner, cancel).error
    assert list(planner_views.iterdir()) == []


def test_agent_settings_in_the_view_are_checked(
    plan: Plan, planner_views: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = FakeRunner(answer(tmp_path / "a.jsonl"), unexcluded_settings=[".mcp.json"])
    monkeypatch.setattr(
        "spoolhq.services.agents.repo_settings.settings_files",
        lambda root: [".mcp.json"] if root.is_relative_to(planner_views) else [],
    )
    with pytest.raises(PlannerError, match="agent settings SpoolHQ can't override"):
        plan(runner)
    assert runner.calls == [] and list(planner_views.iterdir()) == []


def test_only_leftovers_are_deleted_by_the_next_plan(
    plan_project: Path, projects_dir: Path, home: Path, planner_views: Path, tmp_path: Path
) -> None:
    """Also by a plan that needs no view."""
    for name in ("view-old", "view-running", "mine"):
        (planner_views / name / "demo").mkdir(parents=True)
    (planner_views / "view-old" / "lock").write_text("1\n", encoding="utf-8")
    kept = ["mine", "view-running"]
    if os.name != "nt":
        (planner_views / "view-link").symlink_to(tmp_path, target_is_directory=True)
        kept.insert(1, "view-link")
    runner = FakeRunner(DASHBOARD_PLAN)
    with acquire_lock(planner_views / "view-running" / "lock"):
        generate_plan(
            "demo", runner, projects_dir=projects_dir, home=home, cancel=threading.Event()
        )
    assert sorted(p.name for p in planner_views.iterdir()) == kept
    assert (planner_views / "view-running" / "demo").is_dir()


# --- allow_deletions --------------------------------------------------------------------


def unmatched(projects_dir: Path) -> list[tuple[str, tuple[str, ...]]]:
    found = plan_overview("demo", projects_dir=projects_dir).warnings
    return [(w.message, w.ticket_ids) for w in found if w.code == "unmatched_deletions"]


WARNING = f"T01: allow_deletions matched no file when the plan was made: '{WRONG}'"


def test_a_glob_that_matches_nothing_is_asked_about_once(
    plan: Plan, projects_dir: Path, tmp_path: Path
) -> None:
    right = answer(tmp_path / "right.jsonl", RIGHT)
    runner = FakeRunner([answer(tmp_path / "wrong.jsonl", WRONG, RIGHT), right])
    result = plan(runner)
    assert (result.error, result.attempts) == (None, 2)
    prompt = runner.calls[1][0]
    assert f"- T01: allow_deletions: '{WRONG}' matches no file" in prompt
    assert "A file that an earlier ticket creates may stay" in prompt
    assert unmatched(projects_dir) == []
    assert plan(FakeRunner([right])).attempts == 1


@pytest.mark.parametrize("second", ["same", "invalid", "fails"])
def test_what_is_left_after_the_retry_is_a_warning(
    plan: Plan, stack: PlannedStack, projects_dir: Path, tmp_path: Path, second: str
) -> None:
    wrong = answer(tmp_path / "wrong.jsonl", WRONG)
    invalid = answer(tmp_path / "invalid.jsonl", estimate_h="many")
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    result = plan(FakeRunner([wrong, {"same": wrong, "invalid": invalid, "fails": empty}[second]]))
    assert (result.error, result.attempts) == (None, 2)
    assert unmatched(projects_dir) == [(WARNING, ("T01",))]
    assert plan_overview("demo", projects_dir=projects_dir).problems == ()

    [path] = (projects_dir / "demo" / "tickets").iterdir()  # the user fixes the entry
    path.write_text(path.read_text("utf-8").replace(WRONG, RIGHT), "utf-8")
    assert unmatched(projects_dir) == []


def test_an_existing_repository_is_checked_by_its_tracked_files(
    plan_project: Path, git_repo: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    (git_repo / "tests").mkdir()
    (git_repo / "tests" / "test_a.py").write_text("", encoding="utf-8")
    (plan_project / "CONTEXT.md").write_text(SPEC, encoding="utf-8")
    runner = FakeRunner(answer(tmp_path / "a.jsonl", "tests/*.py"))

    def attempts() -> int:
        return generate_plan(
            "demo", runner, projects_dir=projects_dir, home=home, cancel=threading.Event()
        ).attempts

    assert attempts() == 2
    run_git(git_repo, "add", "tests")
    assert attempts() == 1
    assert runner.calls[-1][1].worktree == git_repo


@pytest.mark.usefixtures("git_identity")
def test_files_of_the_waiting_template_are_there(
    plan: Plan, stack: PlannedStack, projects_dir: Path, tmp_path: Path
) -> None:
    workspace = projects_dir / "demo"
    write_choice(workspace, stack.choice)
    inputs = [FORM, "frontend/src", "data/runs.csv"]
    assert plan(FakeRunner(answer(tmp_path / "a.jsonl", inputs=inputs))).error is None
    found = plan_overview("demo", projects_dir=projects_dir).missing_inputs
    assert [(p.path, p.state) for p in found] == [("data/runs.csv", "missing")]

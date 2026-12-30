"""No agent, and nothing SpoolHQ runs for one, changes ``.spoolhq/`` in the repository, in any
project and in any spelling (T137)."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.git import conclude_merge, merge_in
from spoolhq.services.projects import load_project, plan_files, save_project
from spoolhq.services.runloop import Delivery, LocalIntegrator, integration
from spoolhq.services.runloop.guards import edited_plan, protected_edit
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.conftest import GITHUB_URL, commit_file, fake_tool_cmd, make_github_remote, run_git
from tests.repo_plan import REPO_PLAN_ENV, commit_plan, confirm_now, move_into_repo
from tests.services.runloop.conftest import (
    PASSING,
    Hooked,
    LoopFactory,
    ManualClock,
    Transcripts,
)
from tests.services.runloop.test_guards import branch, ctx
from tests.services.runloop.test_notes_files import outcome, run
from tests.services.runloop.test_repair import FORMAT_FAILING

KEPT = ".spoolhq/features/F01-greet.md"


@pytest.mark.parametrize(
    "path",
    [
        ".spoolhq/tickets/T01-x.md",
        ".spoolhq",
        ".SpoolHQ/x",
        ".SPOOLHQ/x",
        ".\u017fpoolhq/x",
        ".spool\u200bhq/x",
        ".spoolhq./x",
        ".spoolhq /x",
        ".spoolhq\\x",
        ".spoolhq::$INDEX_ALLOCATION/x",
        "SPOOLH~1/x",
    ],
)
def test_every_spelling_is_the_plans_folder(path: str) -> None:
    assert plan_files(["a.py", "", path]) == [path]


@pytest.mark.parametrize(
    "path", ["spoolhq/x", ".spoolhq-old/x", "docs/spoolhq/x", "sub/.spoolhq/x", ".spool/x"]
)
def test_other_folders_are_not(path: str) -> None:
    assert plan_files([path]) == []


# --- the guard ----------------------------------------------------------------------------


@pytest.mark.usefixtures("git_identity")
def test_a_plan_commit_that_came_in_from_main_does_not_count(git_repo: Path) -> None:
    base = branch(git_repo)
    commit_file(git_repo, "mine.py", "x\n", "attempt")
    run_git(git_repo, "checkout", "--quiet", "main")
    commit_plan(git_repo, {"tickets/T02-new.md": "new\n"})
    assert edited_plan(ctx(git_repo, base)) == []
    run_git(git_repo, "checkout", "--quiet", "feat")
    run_git(git_repo, "merge", "--quiet", "--no-edit", "main")
    assert edited_plan(ctx(git_repo, base)) == []
    # Solving a conflict by throwing main's version away is a change again.
    commit_plan(git_repo, {"tickets/T02-new.md": None})
    assert protected_edit(ctx(git_repo, base)) == (
        "The agent changed the plan: .spoolhq/tickets/T02-new.md; put them back"
    )


@pytest.mark.usefixtures("git_identity")
def test_the_integrations_merge_takes_nothing_new_from_the_folder(git_repo: Path) -> None:
    branch(git_repo)
    commit_file(git_repo, "mine.py", "x\n", "attempt")
    run_git(git_repo, "checkout", "--quiet", "main")
    commit_plan(git_repo, {"tickets/T02-new.md": "new\n"})
    run_git(git_repo, "checkout", "--quiet", "feat")
    assert merge_in(git_repo, "main").changed
    (git_repo / ".spoolhq" / "tickets" / "T03-planted.md").write_text("x", encoding="utf-8")
    (git_repo / ".SPOOLHQ").mkdir(exist_ok=True)
    (git_repo / ".SPOOLHQ" / "planted.md").write_text("x", encoding="utf-8")
    (git_repo / "made.txt").write_text("x", encoding="utf-8")
    conclude_merge(git_repo, "merge", without=".spoolhq")
    files = run_git(git_repo, "ls-files").splitlines()
    assert "made.txt" in files and not [name for name in files if "planted" in name]
    assert ".spoolhq/tickets/T02-new.md" in files


# --- whole runs ---------------------------------------------------------------------------


@pytest.fixture(params=["machine", "repository"])
def place(
    request: pytest.FixtureRequest, project: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> str:
    """Where the plan is; ``.spoolhq/`` is in the repository either way, and in the worktree
    too, because the repository uses sparse checkout itself (``test_plan_not_in_worktree.py``
    has the usual worktree, without it)."""
    run_git(repo, "config", "core.sparseCheckout", "true")
    commit_file(repo, "README.md", "# demo\n\nMore.\n", "more")
    commit_plan(repo, {"features/F01-greet.md": "Greet.\n"})
    if request.param == "repository":
        monkeypatch.setenv(REPO_PLAN_ENV, "1")
        move_into_repo(project, repo)
    return str(request.param)


def new(tree: Path) -> str:
    (tree / ".spoolhq" / "tickets").mkdir(parents=True, exist_ok=True)
    (tree / ".spoolhq" / "tickets" / "T99-mine.md").write_text("x\n", encoding="utf-8")
    return ".spoolhq/tickets/T99-mine.md"


def changed(tree: Path) -> str:
    (tree / KEPT).write_text("Greet twice.\n", encoding="utf-8")
    return KEPT


def deleted(tree: Path) -> str:
    (tree / KEPT).unlink()
    return KEPT


def moved(tree: Path) -> str:
    (tree / KEPT).rename(tree / "F01.md")
    return KEPT


def other_case(tree: Path) -> str:
    run_git(tree, "config", "core.ignorecase", "false")
    (tree / ".SPOOLHQ").mkdir(exist_ok=True)
    (tree / ".SPOOLHQ" / "mine.md").write_text("x\n", encoding="utf-8")
    # Staged by name: macOS and Windows put the file into the folder that is there.
    sha = run_git(tree, "hash-object", "-w", ".SPOOLHQ/mine.md").strip()
    (tree / ".SPOOLHQ" / "mine.md").unlink()
    run_git(tree, "update-index", "--add", "--cacheinfo", f"100644,{sha},.SPOOLHQ/mine.md")
    run_git(tree, "commit", "--quiet", "--no-verify", "-m", "mine")
    run_git(tree, "checkout", "--quiet", "--", ".SPOOLHQ/mine.md")
    return ".SPOOLHQ/mine.md"


def link(tree: Path) -> str:
    source = tree.parent / "target"
    source.write_text("../README.md", encoding="utf-8", newline="\n")
    sha = run_git(tree, "hash-object", "-w", "--no-filters", str(source)).strip()
    run_git(tree, "update-index", "--add", "--cacheinfo", f"120000,{sha},.spoolhq/link.md")
    run_git(tree, "commit", "--quiet", "--no-verify", "-m", "link")
    run_git(tree, "checkout", "--quiet", "--", ".spoolhq/link.md")
    return ".spoolhq/link.md"


@pytest.mark.integration
@pytest.mark.parametrize("act", [new, changed, deleted, moved, other_case, link])
def test_an_attempt_that_changes_the_plan_goes_back_and_never_merges(
    act: Callable[[Path], str],
    place: str,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    clock: ManualClock,
) -> None:
    before = run_git(repo, "rev-parse", "main:.spoolhq")
    named: list[str] = []

    def once(policy: AgentPolicy) -> None:
        if not named:
            named.append(act(policy.worktree))

    fake = FakeRunner([transcripts.implement(), transcripts.implement({"b.py": "y = 1\n"})] * 3)
    loop, gates = make_loop(Hooked(fake, once), [], integrator=LocalIntegrator(clock=clock))
    run(loop)
    status, _, attempts = outcome(registry)
    # Sent back, and blocked when the next attempt left it as it was.
    assert status is RunStatus.BLOCKED and gates.calls == [] and len(attempts) == 2
    assert f"The agent changed the plan: {named[0]}; put them back" in fake.calls[1][0]
    assert "`.spoolhq/`" in fake.calls[0][0]
    assert run_git(repo, "rev-parse", "main:.spoolhq") == before
    assert ".SPOOLHQ" not in run_git(repo, "ls-tree", "--name-only", "main")


@pytest.mark.integration
def test_putting_it_back_is_enough(
    place: str,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    clock: ManualClock,
) -> None:
    before = run_git(repo, "rev-parse", "main:.spoolhq")
    acts = [changed, lambda tree: (tree / KEPT).write_bytes(b"Greet.\n")]
    fake = FakeRunner([transcripts.implement(), transcripts.implement({"b.py": "y = 1\n"})])
    runner = Hooked(fake, lambda policy: acts.pop(0)(policy.worktree))
    loop, _ = make_loop(
        runner, [transcripts.review("approve")], integrator=LocalIntegrator(clock=clock)
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE, outcome(registry)
    assert run_git(repo, "rev-parse", "main:.spoolhq") == before


@pytest.mark.integration
@pytest.mark.parametrize("pull_request", [False, True], ids=["merge", "pull request"])
def test_what_the_formatter_writes_there_is_refused_at_the_merge(
    pull_request: bool,
    place: str,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    projects_dir: Path,
    clock: ManualClock,
    tmp_path: Path,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.git.remote = GITHUB_URL if pull_request else None
    formats = {"format": fake_tool_cmd("append", KEPT), "format_check": fake_tool_cmd("pass")}
    if place == "machine":
        settings.commands = settings.commands.model_copy(update=formats)
    save_project(settings, projects_dir=projects_dir)
    if place == "repository":
        shared = json.loads(run_git(repo, "show", "main:.spoolhq/project.yaml"))
        shared["commands"] |= formats
        commit_plan(repo, {"project.yaml": json.dumps(shared)})
        confirm_now(projects_dir)
    if pull_request:
        make_github_remote(repo, tmp_path / "remote.git")
    before = run_git(repo, "rev-parse", "main")
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        gates=[FORMAT_FAILING, PASSING],
        integrator=Delivery(clock=clock),
    )
    run(loop)
    status, reason, _ = outcome(registry)
    assert status is RunStatus.BLOCKED
    assert f"refusing to merge a change to the plan: {KEPT}" in (reason or "")
    assert run_git(repo, "rev-parse", "main") == before


@pytest.mark.integration
def test_a_plan_commit_in_the_middle_of_the_merge_starts_it_over(
    place: str,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    clock: ManualClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real, done = integration.merge_in, []

    def after_an_edit(worktree: Path, name: str) -> object:
        if not done:
            done.append(commit_plan(repo, {"features/F01-greet.md": "Greet all.\n"}))
        return real(worktree, name)

    monkeypatch.setattr(integration, "merge_in", after_an_edit)
    loop, _ = make_loop(
        [transcripts.implement()],
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE, outcome(registry)
    assert run_git(repo, "show", f"main:{KEPT}") == "Greet all.\n"

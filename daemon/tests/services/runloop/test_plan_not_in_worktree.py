"""Whole runs in a project with ``.spoolhq/`` in its repository: no ticket's worktree shows it,
and nothing that is written there gets into a commit (T157)."""

import os
import shlex
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.gates import run_gates
from spoolhq.services.git import WorktreeManager, plan_folder, runner
from spoolhq.services.runloop import GitHubPoller, LocalIntegrator, RunContext, gitlink
from spoolhq.services.runloop.lock_commits import restore
from spoolhq.services.runs import EventKind, RunLog, RunRegistry, RunStatus
from tests.conftest import commit_file, fake_tool_cmd, run_git
from tests.repo_plan import REPO_PLAN_ENV, commit_plan, confirm_now, move_into_repo
from tests.services.runloop.conftest import Hooked, LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_integration import hooked, on_first
from tests.services.runloop.test_notes_files import outcome, run
from tests.services.runloop.test_pull_requests import (
    BRANCH,
    FakeGitHub,
    bare,
    fake,
    start,
    token,
)
from tests.services.runloop.test_resolver import found
from tests.services.runloop.test_resolver_merge import ALLOW, chain, resolve_t01
from tests.services.runloop.test_smoke_gate import set_commands
from tests.services.runloop.test_unattended import configure, status

__all__ = ["bare", "chain", "fake", "token"]  # fixtures

pytestmark = pytest.mark.integration

KEPT = ".spoolhq/features/F01-greet.md"
GONE = "the plan is SpoolHQ's; what was written there is gone"
# What `prettier --check .` and `prettier --write .` do, for every file.
TOOL = """\
import pathlib, sys
END = b"# formatted\\n"
files = [p for p in pathlib.Path(".").rglob("*") if p.is_file() and ".git" not in p.parts]
wrong = [p for p in files if not p.read_bytes().endswith(END)]
if sys.argv[1] == "write":
    for path in wrong:
        path.write_bytes(path.read_bytes() + END)
elif sys.argv[1] == "check":
    sys.exit(f"not formatted: {wrong}" if wrong else 0)
else:
    sys.exit("the plan!" if any(".spoolhq" in p.parts for p in files) else 0)
"""


@pytest.fixture
def disk(monkeypatch: pytest.MonkeyPatch, worktrees: Path) -> list[Any]:
    """The git commands that brought ``.spoolhq/`` to a ticket's disk."""
    brought: list[Any] = []
    real = runner._spawn

    def watch(command: list[str], cwd: Path, *args: Any) -> Any:
        before = os.path.lexists(cwd / ".spoolhq")
        result = real(command, cwd, *args)
        if worktrees in cwd.parents and not before and os.path.lexists(cwd / ".spoolhq"):
            brought.append(command)
        return result

    monkeypatch.setattr(runner, "_spawn", watch)
    return brought


@pytest.fixture
def plan(repo: Path, project: Path) -> str:
    """The plan in the repository, while the project's own is on the machine; its tree."""
    commit_plan(repo, {"features/F01-greet.md": "Greet.\n", "CONTEXT.md": "Hello.\n"})
    return tree(repo)


def tree(repo: Path, ref: str = "main") -> str:
    return run_git(repo, "rev-parse", f"{ref}:.spoolhq").strip()


def phases(log: RunLog) -> list[str]:
    return [str(e.payload["text"]) for e in log.events_since(0) if e.kind is EventKind.RUN_PHASE]


def warnings(registry: RunRegistry) -> list[str]:
    log = registry.get("demo").run_log
    attempts = log.list_attempts(log.list_runs()[-1].id)
    return [text for a in attempts for text in (a.commands or {}).get("warnings", [])]


# --- checks that look at every file -------------------------------------------------------


@pytest.mark.parametrize("place", ["machine", "repository"])
@pytest.mark.parametrize("formatter", [False, True], ids=["check", "rewrite"])
def test_a_project_whose_tools_look_at_every_file_delivers_a_ticket(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    project: Path,
    projects_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    disk: list[Any],
    place: str,
    formatter: bool,
) -> None:
    script = tmp_path / "tool.py"
    script.write_text(TOOL, encoding="utf-8", newline="\n")

    def tool(what: str) -> str:
        return shlex.join([Path(sys.executable).as_posix(), script.as_posix(), what])

    commands = {"lint": tool("look"), "test": fake_tool_cmd("pass"), "format_check": tool("look")}
    if formatter:
        commands |= {"format": tool("write"), "format_check": tool("check")}
    set_commands(projects_dir, **commands)
    commit_plan(repo, {"features/F01-greet.md": "Greet.\n"})
    if place == "repository":
        monkeypatch.setenv(REPO_PLAN_ENV, "1")
        move_into_repo(project, repo)
    before, config = tree(repo), run_git(repo, "config", "--list")
    fake = FakeRunner([transcripts.implement()])
    loop, _ = make_loop(
        fake, [transcripts.review("approve")], integrator=LocalIntegrator(clock=clock)
    )
    loop.gates = run_gates
    run(loop)

    assert outcome(registry) == (RunStatus.DONE, None, [("initial", "approved")])
    assert tree(repo) == before and disk == [] and warnings(registry) == []
    assert run_git(repo, "show", "main:hello.py").endswith("# formatted\n") == formatter
    assert run_git(repo, "config", "--list") == config  # the user's and the repository's
    prompt = fake.calls[0][0]
    assert "- SpoolHQ keeps the project's plan, and your ticket is in this prompt.\n" in prompt
    assert ".spoolhq/" not in prompt.split("## The ticket")[0]


def test_a_plan_that_gitignore_covers_works_in_a_run(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(REPO_PLAN_ENV, "1")
    move_into_repo(project, repo)
    (repo / ".gitignore").write_text(".*\n", encoding="utf-8", newline="\n")
    run_git(repo, "add", "--force", ".gitignore")
    run_git(repo, "commit", "--quiet", "-m", "ignore")
    confirm_now(project.parent)
    before = tree(repo)
    writes = Hooked(FakeRunner([transcripts.implement()]), lambda p: added(p.worktree))
    integrator = LocalIntegrator(clock=clock)
    loop, _ = make_loop(writes, [transcripts.review("approve")], integrator=integrator)
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE and tree(repo) == before
    assert warnings(registry) == [f"removed .spoolhq/new.md: {GONE}"]


# --- main moves ---------------------------------------------------------------------------


@pytest.mark.parametrize("conflict", [False, True])
def test_a_plan_that_changes_during_the_ticket_stays_as_main_has_it(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    plan: str,
    disk: list[Any],
    conflict: bool,
) -> None:
    def main_moves() -> None:
        files = {"CONTEXT.md": "Hello all.\n", "features/F01-greet.md": None, "new.md": "n\n"}
        commit_plan(repo, files)
        if conflict:
            commit_file(repo, "hello.py", "x = 0\n", "main's hello")

    transcript = [transcripts.implement(), transcripts.implement({"hello.py": "x = 2\n"})]
    agent, fake = hooked(transcript, on_first(main_moves))
    write_again = Hooked(agent, lambda p: added(p.worktree) and None)  # in the merge as well
    integrator = LocalIntegrator(clock=clock)
    loop, _ = make_loop(write_again, [transcripts.review("approve")] * 2, integrator=integrator)
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE, outcome(registry)
    assert len(fake.calls) == 1 + conflict and disk == []
    assert tree(repo) != plan and tree(repo) == tree(repo, "main^")
    assert ".spoolhq" not in run_git(repo, "diff", "--name-only", "main^", "main")


# --- what an agent writes there -----------------------------------------------------------


def write(worktree: Path, name: str) -> None:
    (worktree / name).parent.mkdir(parents=True, exist_ok=True)
    (worktree / name).write_text("Mine.\n", encoding="utf-8", newline="\n")


def added(worktree: Path) -> str:
    write(worktree, ".spoolhq/new.md")
    return ".spoolhq/new.md"


def overwritten(worktree: Path) -> str:
    write(worktree, KEPT)
    return KEPT


def written_and_deleted(worktree: Path) -> None:
    write(worktree, KEPT)
    # Any command of SpoolHQ's that sees the file makes git drop its mark.
    runner.run_git(["reset", "--quiet", "HEAD"], worktree)
    (worktree / KEPT).unlink()
    (worktree / KEPT).parent.rmdir()
    (worktree / ".spoolhq").rmdir()
    assert run_git(worktree, "status", "--porcelain") == f" D {KEPT}\n"


def linked(worktree: Path) -> str:
    outside = worktree.parent / "outside"
    write(outside, "kept.md")
    (worktree / ".spoolhq").symlink_to(outside, target_is_directory=True)
    return ".spoolhq"


@pytest.mark.parametrize("act", [added, overwritten, written_and_deleted, linked])
def test_what_an_agent_writes_there_costs_no_attempt_and_leaves_no_trace(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    worktrees: Path,
    plan: str,
    request: pytest.FixtureRequest,
    act: Callable[[Path], str | None],
) -> None:
    if act is linked:
        request.getfixturevalue("symlinks")
    names: list[str | None] = []
    agent = Hooked(FakeRunner([transcripts.implement()]), lambda p: names.append(act(p.worktree)))
    integrator = LocalIntegrator(clock=clock)
    loop, _ = make_loop(agent, [transcripts.review("approve")], integrator=integrator)
    run(loop)
    assert outcome(registry) == (RunStatus.DONE, None, [("initial", "approved")])
    assert tree(repo) == plan
    expected = [f"removed {name}: {GONE}" for name in names if name]
    assert warnings(registry) == expected
    log = registry.get("demo").run_log
    assert [t for t in phases(log) if " · git · " in t] == [f"T01 · git · {t}" for t in expected]
    if act is linked:
        assert (worktrees / "demo" / "outside" / "kept.md").read_bytes() == b"Mine.\n"


def refuse(path: Path) -> None:
    raise PermissionError(13, "Permission denied", str(path / "new.md"))


def test_what_cannot_be_removed_blocks_with_its_path_until_it_can(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    plan: str,
) -> None:
    configure(projects_dir, resolve_blocks=True)
    agent = Hooked(FakeRunner([transcripts.implement()] * 2), lambda p: added(p.worktree) and None)
    integrator = LocalIntegrator(clock=clock)
    loop, gates = make_loop(agent, [transcripts.review("approve")], integrator=integrator)
    with monkeypatch.context() as patch:
        patch.setattr(plan_folder, "remove_path", refuse)
        run(loop)
    result, reason, _ = outcome(registry)
    assert result is RunStatus.BLOCKED and gates.calls == [] and found(registry) == []
    assert "cannot remove .spoolhq/new.md: Permission denied" in (reason or "")
    loop.unblock("demo", "T01", "Fixed the rights.")
    loop.wait("demo")
    assert status(projects_dir, "T01") == "done" and tree(repo) == plan


def test_another_spelling_of_the_folder_is_refused(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    plan: str,
) -> None:
    apart = not (repo / ".SPOOLHQ").exists()  # does the disk tell the cases apart?
    agent = Hooked(
        FakeRunner([transcripts.implement(), transcripts.implement({"b.py": "y = 1\n"})]),
        lambda p: write(p.worktree, ".SpoolHQ/x.md"),
    )
    reviews = [] if apart else [transcripts.review("approve")]
    loop, _ = make_loop(agent, reviews, integrator=LocalIntegrator(clock=clock))
    run(loop)
    assert outcome(registry)[0] is (RunStatus.BLOCKED if apart else RunStatus.DONE)
    assert tree(repo) == plan and ".SpoolHQ" not in run_git(repo, "ls-tree", "main")


# --- the other steps ----------------------------------------------------------------------


def test_the_resolver_and_its_own_commit_leave_the_plan_alone(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    projects_dir: Path,
    chain: None,
    plan: str,
    disk: list[Any],
) -> None:
    configure(projects_dir, resolve_blocks=True, unattended_allow=ALLOW)
    resolve_t01(make_loop, transcripts, clock)
    assert [r.status for r in found(registry)] == ["applied"]
    assert status(projects_dir, "T01") == "done" and tree(repo) == plan and disk == []


def test_restoring_a_lockfile_leaves_the_plan_alone(repo: Path, worktrees: Path, plan: str) -> None:
    commit_file(repo, "uv.lock", "old\n", "lock")
    wt = WorktreeManager(repo, "demo", "main", worktrees).create("T01", "Say hi", 1)
    commit_file(wt.path, "uv.lock", "new\n", "attempt")
    restore(cast(RunContext, SimpleNamespace(worktree=wt)), "HEAD^", ["uv.lock"])
    assert run_git(wt.path, "status", "--porcelain") == "M  uv.lock\n"
    assert not (wt.path / ".spoolhq").exists() and tree(wt.path, "HEAD") == plan


def test_a_run_goes_on_after_a_crash_before_the_look(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    plan: str,
) -> None:
    def crash(*_: object) -> None:
        raise RuntimeError("stopped here")

    acts = [overwritten]
    agent = Hooked(
        FakeRunner([transcripts.implement()] * 2),
        lambda p: acts.pop()(p.worktree) and None if acts else None,
    )
    integrator = LocalIntegrator(clock=clock)
    loop, _ = make_loop(agent, [transcripts.review("approve")], integrator=integrator)
    with monkeypatch.context() as patch:
        patch.setattr(gitlink, "check_after_agent", crash)
        run(loop)
    assert outcome(registry)[0] is RunStatus.PAUSED
    loop.resume("demo")
    loop.wait("demo")
    assert outcome(registry)[0] is RunStatus.DONE and tree(repo) == plan
    assert warnings(registry) == [f"removed {KEPT}: {GONE}"]


def test_a_git_that_fails_while_hiding_the_plan_is_named(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    worktrees: Path,
    plan: str,
) -> None:
    loop, _ = make_loop([transcripts.implement(outcome="usage_limit")])
    run(loop)
    lock = repo / ".git" / "worktrees" / "T01" / "index.lock"  # a crash left it
    lock.touch()
    loop.resume("demo")
    loop.wait("demo")
    result, reason, _ = outcome(registry)
    assert result is RunStatus.BLOCKED
    assert (reason or "").startswith("The plan can't be kept out of the worktree: git reset failed")
    loop.discard("demo", "T01")
    assert not (worktrees / "demo" / "T01").exists() and tree(repo) == plan
    assert run_git(repo, "status", "--porcelain") == ""


def test_a_persons_change_to_the_plan_on_the_pull_request_is_taken_out(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    fake: FakeGitHub,
    token: str,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    bare: Path,
    tmp_path: Path,
    disk: list[Any],
) -> None:
    commit_plan(repo, {"features/F01-greet.md": "Greet.\n"})
    run_git(repo, "push", "--quiet", str(bare), "main")
    agent = FakeRunner([transcripts.implement(), transcripts.implement({"hello.py": "y = 1\n"})])
    loop = start(make_loop, agent, [transcripts.review("approve")] * 2, fake, clock)
    work = tmp_path / "person"
    run_git(tmp_path, "clone", "--quiet", "--branch", BRANCH, str(bare), str(work))
    run_git(work, "config", "user.name", "Person")
    run_git(work, "config", "user.email", "person@example.invalid")
    commit_plan(work, {"features/F01-greet.md": "Theirs.\n", "features/F02.md": "Theirs.\n"})
    run_git(work, "push", "--quiet", "origin", BRANCH)
    fake.request_changes(1, "Please rename x.", [])
    GitHubPoller(loop, registry, github=fake.client, clock=clock).sync("demo")
    loop.wait("demo")
    result, reason, attempts = outcome(registry)
    assert result is RunStatus.AWAITING_APPROVAL and "PR #1 updated" in (reason or "")
    assert attempts == [("initial", "approved"), ("pr_changes", "approved")]
    assert tree(bare, BRANCH) == tree(bare) and disk == []
    [text] = warnings(registry)
    assert text == f"put back {KEPT}, .spoolhq/features/F02.md: the plan is SpoolHQ's"


# --- as before ----------------------------------------------------------------------------


def test_a_repository_with_its_own_sparse_checkout_shows_the_plan_and_says_so_once(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    plan: str,
) -> None:
    run_git(repo, "config", "core.sparseCheckout", "true")
    seen: list[bool] = []

    def look(policy: AgentPolicy) -> None:
        seen.append((policy.worktree / KEPT).is_file())

    fake = FakeRunner([transcripts.implement()])
    integrator = LocalIntegrator(clock=clock)
    loop, _ = make_loop(Hooked(fake, look), [transcripts.review("approve")], integrator=integrator)
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE and tree(repo) == plan and seen == [True]
    said = [t for t in phases(registry.get("demo").run_log) if "sparse checkout" in t]
    why = "the repository uses sparse checkout itself, so .spoolhq/ stays in the worktree"
    assert said == [f"T01 · worktree · {why}"]
    assert "Never add, change, move or delete anything under `.spoolhq/`" in fake.calls[0][0]


def test_a_worktree_from_before_goes_on_as_it_was(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    repo: Path,
    worktrees: Path,
    plan: str,
) -> None:
    seen: list[bool] = []
    agent = Hooked(
        FakeRunner([transcripts.implement(outcome="usage_limit"), transcripts.implement()]),
        lambda p: seen.append((p.worktree / KEPT).is_file()),
    )
    integrator = LocalIntegrator(clock=clock)
    loop, _ = make_loop(agent, [transcripts.review("approve")], integrator=integrator)
    run(loop)
    (repo / ".git" / "worktrees" / "T01" / "info" / "sparse-checkout").unlink()
    old = worktrees / "demo" / "T01"
    run_git(old, "update-index", "--no-skip-worktree", KEPT, ".spoolhq/CONTEXT.md")
    run_git(old, "checkout", "--quiet", "--", ".spoolhq")
    loop.resume("demo")
    loop.wait("demo")
    assert outcome(registry)[0] is RunStatus.DONE and seen == [False, True]
    assert tree(repo) == plan and warnings(registry) == []


def test_a_run_without_a_plan_gets_no_new_git_command_but_the_look_for_one(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    clock: ManualClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []
    real = runner._spawn

    def record(command: list[str], *args: Any) -> Any:
        seen.append(command)
        return real(command, *args)

    monkeypatch.setattr(runner, "_spawn", record)
    integrator = LocalIntegrator(clock=clock)
    loop, _ = make_loop(
        [transcripts.implement()], [transcripts.review("approve")], integrator=integrator
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    assert [c for c in seen if "ls-tree" in c and c[-1] == ".spoolhq"]
    ours = {"core.sparseCheckout=true", "core.sparseCheckout", "update-index", "read-tree"}
    assert not [c for c in seen if ours & set(c) or c[-2:] == ["--", ".spoolhq"]]

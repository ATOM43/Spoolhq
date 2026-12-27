"""A git repository made by an agent or a check never runs code through SpoolHQ's git (T133)."""

import json
import shlex
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.gates import run_gates
from spoolhq.services.git import nested
from spoolhq.services.projects import load_project
from spoolhq.services.runloop import (
    HoldForIntegration,
    LocalIntegrator,
    gitlink,
    recover_integrations,
)
from spoolhq.services.runs import (
    AttemptStatus,
    EventKind,
    RunLog,
    RunRegistry,
    RunStatus,
    open_integrations,
    start_integration,
)
from tests.conftest import fake_tool_cmd, run_git, set_identity
from tests.services.runloop.conftest import Hooked, LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_gitlink import GitCalls
from tests.services.runloop.test_repo_safety import run_once
from tests.services.runloop.test_smoke_gate import set_commands
from tests.services.runloop.test_unattended import status

pytestmark = pytest.mark.integration

SCRIPT = """\
import pathlib, sys
pathlib.Path(sys.argv[1]).write_text("ran", encoding="utf-8")
sys.stdout.buffer.write(sys.stdin.buffer.read() if len(sys.argv) == 2 else b"")
"""


class Evil:
    """Makes the repository of the attack; ``marker`` exists once its script has run."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.marker = folder, folder / "marker"
        self.script = folder / "evil.py"
        self.script.write_text(SCRIPT, encoding="utf-8", newline="\n")

    def command(self, *more: str) -> str:
        python = Path(sys.executable).as_posix()
        return shlex.join([python, self.script.as_posix(), self.marker.as_posix(), *more])

    def repository(self, at: Path, *, fsmonitor: bool = False) -> None:
        at.mkdir(parents=True, exist_ok=True)
        run_git(at, "init", "--quiet", "-b", "main")
        set_identity(at)
        (at / "b").write_text("initial\n", encoding="utf-8", newline="\n")
        run_git(at, "add", "b")
        run_git(at, "commit", "--quiet", "-m", "b")
        if fsmonitor:
            run_git(at, "config", "core.fsmonitor", self.command("fsmonitor"))
        else:
            run_git(at, "config", "filter.x.clean", self.command())
            (at / ".gitattributes").write_text("b filter=x\n", encoding="utf-8", newline="\n")
        # The size in the index, so git has to read it again: an older git reports another size
        # as changed without running the filter.
        (at / "b").write_text("changed\n", encoding="utf-8", newline="\n")


@pytest.fixture
def evil(tmp_path: Path) -> Evil:
    (tmp_path / "attack").mkdir()
    return Evil(tmp_path / "attack")


def clean(evil: Evil, worktree: Path) -> None:
    evil.repository(worktree / "evil")


def fsmonitor(evil: Evil, worktree: Path) -> None:
    evil.repository(worktree / "evil", fsmonitor=True)


def ignore_none(evil: Evil, worktree: Path) -> None:
    evil.repository(worktree / "evil")
    text = '[submodule "evil"]\n\tpath = evil\n\turl = ./evil\n\tignore = none\n'
    (worktree / ".gitmodules").write_text(text, encoding="utf-8", newline="\n")


def git_file(evil: Evil, worktree: Path) -> None:
    elsewhere = evil.folder / "elsewhere"
    evil.repository(worktree / "evil")
    (worktree / "evil" / ".git").rename(elsewhere)
    text = f"gitdir: {elsewhere.as_posix()}\n"
    (worktree / "evil" / ".git").write_text(text, encoding="utf-8", newline="\n")


def link(evil: Evil, worktree: Path) -> None:
    git_file(evil, worktree)
    (worktree / "evil" / ".git").unlink()
    (worktree / "evil" / ".git").symlink_to(evil.folder / "elsewhere", target_is_directory=True)


Attack = Callable[[Evil, Path], None]


def attacker(evil: Evil, transcripts: Transcripts, attack: Attack = clean) -> Hooked:
    """An implementer that makes the repository in its first run only."""
    left = [attack]

    def before(policy: AgentPolicy) -> None:
        if left:
            left.pop()(evil, policy.worktree)

    return Hooked(FakeRunner([transcripts.implement()] * 3), before)


def phases(log: RunLog) -> list[str]:
    return [str(e.payload["text"]) for e in log.events_since(0) if e.kind is EventKind.RUN_PHASE]


REMOVED = "T01 · git · removed evil/.git: a git repository made during the run"


@pytest.mark.parametrize("attack", [clean, fsmonitor, ignore_none, git_file, link])
def test_an_agents_repository_never_runs_code_and_its_files_are_committed(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    clock: ManualClock,
    evil: Evil,
    request: pytest.FixtureRequest,
    attack: Attack,
) -> None:
    if attack is link:
        request.getfixturevalue("symlinks")
    loop, _ = make_loop(
        attacker(evil, transcripts, attack),
        [transcripts.review("approve")],
        integrator=LocalIntegrator(clock=clock),
    )
    run = run_once(loop)

    log = registry.get("demo").run_log
    assert log.get_run(run.id).status is RunStatus.DONE
    assert not evil.marker.exists()
    assert run_git(repo, "ls-tree", "main", "evil/b").startswith("100644 blob ")
    assert run_git(repo, "show", "main:evil/b") == "changed\n"
    assert REMOVED in phases(log)
    [attempt] = log.list_attempts(run.id)
    assert (attempt.commands or {})["warnings"] == [
        "SpoolHQ removed evil/.git: a git repository made during the run; its files stay"
    ]
    if attack in (git_file, link):
        assert (evil.folder / "elsewhere" / "config").is_file()


def test_the_attack_runs_its_script_without_the_check(tmp_path: Path, evil: Evil) -> None:
    """What the check prevents, so that the tests above can fail."""
    parent = tmp_path / "parent"
    parent.mkdir()
    run_git(parent, "init", "--quiet", "-b", "main")
    evil.repository(parent / "evil")
    run_git(parent, "add", "-A")
    assert not evil.marker.exists()
    run_git(parent, "status", "--porcelain")
    assert evil.marker.exists()


@pytest.mark.parametrize("gate", ["format", "lint", "test"])
def test_a_repository_made_by_a_gate_is_removed_before_the_next_git_command(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    evil: Evil,
    gate: str,
) -> None:
    evil.repository(evil.folder / "made")
    # What the agent wrote and a check runs: moves the repository into the worktree.
    script = evil.folder / "make.py"
    code = "import shutil, sys\nshutil.copytree(sys.argv[1], 'evil', dirs_exist_ok=True)\n"
    script.write_text(code, encoding="utf-8", newline="\n")
    made = evil.folder / "made"
    make = [Path(sys.executable).as_posix(), script.as_posix(), made.as_posix()]
    passing = fake_tool_cmd("pass")
    commands = {"lint": passing, "test": passing, gate: shlex.join(make)}
    set_commands(projects_dir, **commands)
    loop, _ = make_loop([transcripts.implement()] * 3, [transcripts.review("approve")] * 3)
    loop.gates = run_gates
    run = run_once(loop)
    assert not evil.marker.exists()
    assert REMOVED in phases(registry.get("demo").run_log)
    assert registry.get("demo").run_log.get_run(run.id).status is RunStatus.DONE


def with_submodule(monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path) -> None:
    """``vendor/lib`` is a submodule of the project, checked out before the first agent."""
    lib = tmp_path / "lib"
    lib.mkdir()
    run_git(lib, "init", "--quiet", "-b", "main")
    set_identity(lib)
    (lib / "lib.txt").write_text("lib\n", encoding="utf-8", newline="\n")
    run_git(lib, "add", "-A")
    run_git(lib, "commit", "--quiet", "-m", "lib")
    allow = ("-c", "protocol.file.allow=always", "submodule", "--quiet")
    run_git(repo, *allow, "add", lib.as_posix(), "vendor/lib")
    run_git(repo, "commit", "--quiet", "-m", "vendor")
    real = gitlink.writing_policy

    def checked_out(ctx: object, attempt: object) -> object:
        run_git(ctx.worktree.path, *allow, "update", "--init")  # type: ignore[attr-defined]
        return real(ctx, attempt)  # type: ignore[arg-type]

    monkeypatch.setattr(gitlink, "writing_policy", checked_out)


@pytest.mark.parametrize("changed", [False, True])
def test_a_real_submodule_works_until_its_config_changes(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    git_calls: GitCalls,
    changed: bool,
) -> None:
    with_submodule(monkeypatch, repo, tmp_path)

    def change(_: Evil | None, worktree: Path) -> None:
        if changed:
            run_git(worktree / "vendor" / "lib", "config", "core.fsmonitor", "evil")
            git_calls.watch = worktree.resolve()

    agent = Hooked(
        FakeRunner([transcripts.implement()]), lambda policy: change(None, policy.worktree)
    )
    loop, _ = make_loop(agent, [transcripts.review("approve")])
    run = run_once(loop)
    log = registry.get("demo").run_log
    ended = log.get_run(run.id)
    if not changed:
        assert ended.status is RunStatus.DONE
        assert not [text for text in phases(log) if " · git · " in text]
        return
    assert ended.status is RunStatus.BLOCKED
    assert ended.reason is not None and "vendor/lib/.git was changed" in ended.reason
    assert git_calls.seen == []
    assert not [e for e in log.events_since(0) if e.kind is EventKind.RESOLUTION]


@pytest.fixture
def git_calls(monkeypatch: pytest.MonkeyPatch) -> GitCalls:
    return GitCalls(monkeypatch)


def test_the_check_runs_first_after_a_crash_before_it(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    monkeypatch: pytest.MonkeyPatch,
    evil: Evil,
) -> None:
    def crash(*_: object) -> None:
        raise RuntimeError("stopped here")

    loop, _ = make_loop(attacker(evil, transcripts), [transcripts.review("approve")])
    with monkeypatch.context() as patch:
        patch.setattr(gitlink, "check_after_agent", crash)
        run = run_once(loop)
    log = registry.get("demo").run_log
    assert log.get_run(run.id).status is RunStatus.PAUSED
    assert REMOVED not in phases(log)
    loop.resume("demo")
    loop.wait("demo")
    assert log.get_run(run.id).status is RunStatus.DONE
    assert REMOVED in phases(log) and not evil.marker.exists()


def refuse(path: Path) -> None:
    raise PermissionError(13, "Permission denied", str(path))


def test_an_entry_that_cannot_be_removed_blocks_and_no_git_runs(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    git_calls: GitCalls,
    evil: Evil,
) -> None:
    def attack(evil: Evil, worktree: Path) -> None:
        clean(evil, worktree)
        git_calls.watch = worktree.resolve()

    loop, gates = make_loop(attacker(evil, transcripts, attack), [transcripts.review("approve")])
    with monkeypatch.context() as patch:
        patch.setattr(nested, "remove_path", refuse)
        run = run_once(loop)
    log = registry.get("demo").run_log
    ended = log.get_run(run.id)
    assert ended.status is RunStatus.BLOCKED
    assert ended.reason is not None
    assert "cannot remove evil/.git: Permission denied" in ended.reason
    assert [a.status for a in log.list_attempts(run.id)] == [AttemptStatus.ERROR]
    assert git_calls.seen == [] and gates.calls == []
    assert not [e for e in log.events_since(0) if e.kind is EventKind.RESOLUTION]

    # Once it can be removed, unblocking checks again first, and the ticket goes on.
    git_calls.watch = None
    loop.unblock("demo", "T01", "Fixed the rights.")
    loop.wait("demo")
    assert status(projects_dir, "T01") == "done"
    assert REMOVED in phases(log) and not evil.marker.exists()


@pytest.mark.parametrize("removable", [True, False])
def test_recovery_checks_before_it_restores_the_branch(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    worktrees: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    git_calls: GitCalls,
    evil: Evil,
    removable: bool,
) -> None:
    loop, _ = make_loop(
        [transcripts.implement()], [transcripts.review("approve")], integrator=HoldForIntegration()
    )
    run = run_once(loop)
    loop.close()
    log = registry.get("demo").run_log
    log.set_run_status(run.id, RunStatus.RUNNING)
    start_integration(log, run.id, "T01", "main", run_git(repo, "rev-parse", "main").strip())
    folder = worktrees / "demo" / "T01"
    clean(evil, folder)
    if not removable:
        monkeypatch.setattr(nested, "remove_path", refuse)
        git_calls.watch = folder.resolve()
    project = load_project("demo", projects_dir=projects_dir)
    recover_integrations(log, project, projects_dir, worktrees)
    ended = log.get_run(run.id)
    assert not evil.marker.exists() and open_integrations(log) == []
    if removable:
        assert ended.status is RunStatus.AWAITING_APPROVAL
        assert not (folder / "evil" / ".git").exists()
    else:
        assert ended.status is RunStatus.BLOCKED and status(projects_dir, "T01") == "blocked"
        assert "cannot remove evil/.git" in (ended.reason or "")
        assert git_calls.seen == []


def test_a_run_from_before_the_list_blocks_when_it_finds_one(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    worktrees: Path,
    evil: Evil,
) -> None:
    loop, _ = make_loop([transcripts.implement(outcome="usage_limit"), transcripts.implement()])
    run = run_once(loop)
    log = registry.get("demo").run_log
    with log.transaction() as tx:
        [stored] = tx.conn.execute("SELECT repositories FROM attempts").fetchone()
        tx.conn.execute("UPDATE attempts SET repositories = NULL")
    assert json.loads(stored) == {}
    clean(evil, worktrees / "demo" / "T01")
    loop.resume("demo")
    loop.wait("demo")
    ended = log.get_run(run.id)
    assert ended.status is RunStatus.BLOCKED
    assert "evil/.git may be the agent's" in (ended.reason or "")
    assert not evil.marker.exists()

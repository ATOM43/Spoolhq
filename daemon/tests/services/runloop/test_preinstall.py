"""Install before the first implement (T55): once per fresh worktree, a failure blocks."""

from pathlib import Path

from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import RunLoop
from spoolhq.services.runloop.preinstall import LOG_DIR, stamp_text
from spoolhq.services.runs import AttemptStatus, RunRegistry, RunStatus, attempt_dir
from tests.conftest import UNSANDBOXED, commit_file, fake_tool_cmd
from tests.services.runloop.conftest import PASSING, LoopFactory, Transcripts, failing
from tests.services.runloop.test_machine import log_of, phases, run_once, ticket_status


def set_install(projects_dir: Path, command: str) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.install = command
    save_project(settings, projects_dir=projects_dir)


def test_install_runs_once_before_the_first_implement_and_is_skipped_after(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    project: Path,
    tmp_path: Path,
) -> None:
    ran = tmp_path / "installs.txt"
    set_install(projects_dir, fake_tool_cmd("append", ran.as_posix()))
    # The gates fail once, so a second attempt runs in the same worktree.
    loop, _ = make_loop(
        [transcripts.implement(), transcripts.implement()],
        [transcripts.review("approve")],
        gates=[failing("tests/t.py::test_a"), PASSING],
    )

    run = run_once(loop)

    log = log_of(registry)
    assert log.get_run(run.id).status is RunStatus.DONE
    assert ran.read_text(encoding="utf-8") == "ran\n"  # the retry found it installed
    first, second = log.list_attempts(run.id)
    assert (attempt_dir(project, first) / LOG_DIR / "install.log").is_file()
    assert not (attempt_dir(project, second) / LOG_DIR).exists()
    seen = phases(log, run.id)
    assert seen.index("install") < seen.index("implement")
    assert seen.count("install") == 1

    prompt, policy = loop.agents.implementer.calls[0]  # type: ignore[attr-defined]
    commands = load_project("demo", projects_dir=projects_dir).commands
    assert f"Check your work with `{commands.lint}` and `{commands.test}`" in prompt
    # A per-run cache folder outside the worktree, gone after the run.
    assert policy.scratch_dir is not None
    assert not policy.scratch_dir.is_relative_to(policy.worktree)
    assert not policy.scratch_dir.exists()


def test_a_failing_install_blocks_without_starting_the_implementer(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    command = fake_tool_cmd("fail-test")
    set_install(projects_dir, command)
    loop, gates = make_loop([transcripts.implement()])

    run = run_once(loop)

    log = log_of(registry)
    final = log.get_run(run.id)
    assert final.status is RunStatus.BLOCKED
    assert final.reason == (
        f"the install command `{command}` exited with code 1 before the first implement; "
        "fix it in project.yaml or the repository"
    )
    assert loop.agents.implementer.calls == []  # type: ignore[attr-defined]
    assert gates.calls == []
    [attempt] = log.list_attempts(run.id)
    assert attempt.status is AttemptStatus.ERROR
    assert "implement" not in phases(log, run.id)
    assert ticket_status(projects_dir) == "blocked"


def _two_attempts(
    make_loop: LoopFactory, transcripts: Transcripts, files: dict[str, str]
) -> RunLoop:
    """A loop whose first attempt writes ``files`` and fails the gates, so a second
    attempt runs in the same worktree."""
    loop, _ = make_loop(
        [transcripts.implement(files), transcripts.implement()],
        [transcripts.review("approve")],
        gates=[failing("tests/t.py::test_a"), PASSING],
    )
    return loop


def test_a_changed_lockfile_runs_install_again_on_the_next_attempt(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    projects_dir: Path,
    project: Path,
    repo: Path,
    tmp_path: Path,
) -> None:
    (repo / "backend").mkdir()
    commit_file(repo, "backend/uv.lock", "version = 1\n", "add lockfile")
    ran = tmp_path / "installs.txt"
    set_install(projects_dir, fake_tool_cmd("append", ran.as_posix()))
    # The lockfile changes the only way it may (T97): the agent adds a dependency to the
    # manifest and SpoolHQ's lock command rewrites the lockfile.
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.lock = fake_tool_cmd("write", "backend/uv.lock", "version = 1\n# +httpx\n")
    settings.merge_policy.new_dependencies = "allow"
    save_project(settings, projects_dir=projects_dir)
    manifest = '[project]\nname = "app"\ndependencies = ["httpx==0.28.1"]\n'
    loop = _two_attempts(make_loop, transcripts, {"backend/pyproject.toml": manifest})

    run_once(loop)

    assert ran.read_text(encoding="utf-8") == "ran\nran\n"


def test_an_unchanged_lockfile_and_command_still_skip_install(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    projects_dir: Path,
    project: Path,
    repo: Path,
    tmp_path: Path,
) -> None:
    (repo / "backend").mkdir()
    commit_file(repo, "backend/uv.lock", "version = 1\n", "add lockfile")
    ran = tmp_path / "installs.txt"
    set_install(projects_dir, fake_tool_cmd("append", ran.as_posix()))
    loop = _two_attempts(make_loop, transcripts, {"hello.py": "x = 1\n"})

    run_once(loop)

    assert ran.read_text(encoding="utf-8") == "ran\n"


def test_the_stamp_is_the_command_and_the_sandbox_without_a_lockfile(repo: Path) -> None:
    assert stamp_text(repo, "just install", UNSANDBOXED) == "just install\nsandbox: none"
    (repo / "frontend").mkdir()
    commit_file(repo, "frontend/pnpm-lock.yaml", "lockfileVersion: 9\n", "lock")
    first = stamp_text(repo, "just install", UNSANDBOXED)
    assert first.startswith("just install\nsandbox: none\n") and len(first.splitlines()[2]) == 64
    (repo / "frontend" / "pnpm-lock.yaml").write_text("lockfileVersion: 10\n", encoding="utf-8")
    changed = stamp_text(repo, "just install", UNSANDBOXED)
    assert changed != first
    # Other files, untracked lockfiles and look-alike names don't count.
    (repo / "yarn.lock").write_text("untracked\n", encoding="utf-8")
    commit_file(repo, "uv.lock.txt", "nope\n", "not a lockfile")
    assert stamp_text(repo, "just install", UNSANDBOXED) == changed


def test_a_manifest_change_alone_changes_the_stamp_so_install_is_not_skipped(
    repo: Path,
) -> None:
    """T12: package.json gained dependencies its unchanged lockfile lacked, and install
    was skipped on every attempt because the stamp hashed lockfiles only."""
    (repo / "frontend").mkdir()
    commit_file(repo, "frontend/pnpm-lock.yaml", "lockfileVersion: 9\n", "lock")
    commit_file(repo, "frontend/package.json", '{"dependencies": {}}\n', "manifest")
    first = stamp_text(repo, "just install", UNSANDBOXED)
    commit_file(repo, "frontend/package.json", '{"dependencies": {"a": "1.0.0"}}\n', "dep")
    assert stamp_text(repo, "just install", UNSANDBOXED) != first

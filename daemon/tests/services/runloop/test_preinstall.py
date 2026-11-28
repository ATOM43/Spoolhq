"""Install before the first implement (T55): once per fresh worktree, a failure blocks."""

from pathlib import Path

from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop.preinstall import LOG_DIR
from spoolhq.services.runs import AttemptStatus, RunRegistry, RunStatus, attempt_dir
from tests.conftest import fake_tool_cmd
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

"""What goes wrong before the agent starts (T126): a manifest problem reaches the agent with
the user's note, anything else blocks once, and no attempt without an agent counts."""

from pathlib import Path

import pytest

from spoolhq.services.runloop import RunLoop
from spoolhq.services.runloop.retries import retries_used, this_round
from spoolhq.services.runs import AttemptKind, AttemptStatus, RunRegistry, RunStatus
from tests.conftest import fake_tool_cmd
from tests.services.runloop.conftest import LoopFactory, Transcripts
from tests.services.runloop.test_locking import (
    LOCK,
    MANIFEST,
    commit,
    configure,
    configure_retries,
    lock_command,
    package,
    worktree_of,
)
from tests.services.runloop.test_machine import log_of, run_once

pytestmark = pytest.mark.integration  # real git and real lock and install subprocesses

UNPINNED = {MANIFEST: package(**{"left-pad": "^1.3.0"}), "hello.py": "x = 1\n"}
PINNED = {MANIFEST: package(**{"left-pad": "1.3.0"})}
MESSAGE = "must name one exact version, not a range: left-pad ^1.3.0 in frontend/package.json"


@pytest.fixture
def frontend(make_loop: LoopFactory, repo: Path, projects_dir: Path) -> None:
    """Main has a lockfile that install holds its manifest to."""
    commit(repo, MANIFEST, package(), "manifest")
    commit(repo, LOCK, "lockfileVersion: '9.0'\n", "lockfile")
    configure(
        projects_dir,
        lock=lock_command(),
        merge_policy__new_dependencies="allow",
        commands__install=fake_tool_cmd("lockfile-current", MANIFEST, LOCK),
    )


def prompts(loop: RunLoop) -> list[str]:
    return [prompt for prompt, _ in loop.agents.implementer.calls]  # type: ignore[union-attr]


@pytest.mark.usefixtures("frontend")
def test_real_case_2_the_agent_gets_the_manifest_problem_and_pins_the_version(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    loop, _ = make_loop(
        [transcripts.implement(UNPINNED), transcripts.implement(PINNED)],
        [transcripts.review("approve")],
    )
    run = run_once(loop)

    log = log_of(registry)
    assert log.get_run(run.id).status is RunStatus.DONE, log.get_run(run.id).reason
    first, second = log.list_attempts(run.id)
    assert (first.status, second.status) == (AttemptStatus.ERROR, AttemptStatus.APPROVED)
    assert first.agent_started and not first.never_started
    assert (second.lock or {})["status"] == "locked"
    asked = prompts(loop)[1].split("## Fix this first")[1].split("</install_output>")[0]
    assert MESSAGE in asked and 'write `"name": "1.2.3"`' in asked
    assert "Check your work with" not in prompts(loop)[1]  # nothing is installed
    assert "## Fix this first" not in prompts(loop)[0]


@pytest.mark.usefixtures("frontend")
def test_after_a_block_the_agent_gets_the_problem_and_the_users_note(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    configure_retries(projects_dir, 0)
    loop, _ = make_loop(
        [transcripts.implement(UNPINNED), transcripts.implement(PINNED)],
        [transcripts.review("approve")],
    )
    run = run_once(loop)
    log = log_of(registry)
    assert log.get_run(run.id).status is RunStatus.BLOCKED

    loop.unblock("demo", "T01", "Pin left-pad to 1.3.0")
    loop.wait("demo")

    assert log.get_run(run.id).status is RunStatus.DONE, log.get_run(run.id).reason
    prompt = prompts(loop)[1]
    assert "Pin left-pad to 1.3.0" in prompt and MESSAGE in prompt


@pytest.mark.usefixtures("frontend")
@pytest.mark.parametrize("text", ['{"dependencies": {', "<<<<<<< HEAD\n{}\n"])
def test_a_manifest_that_cant_be_read_reaches_the_agent(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
    text: str,
) -> None:
    loop, _ = make_loop(
        [transcripts.implement(UNPINNED), transcripts.implement(PINNED)],
        [transcripts.review("approve")],
    )
    configure_retries(projects_dir, 0)
    run = run_once(loop)
    commit(worktree_of(repo), MANIFEST, text, "broken")
    loop.unblock("demo", "T01", "carry on")
    loop.wait("demo")

    assert "SpoolHQ can't read frontend/package.json; fix its syntax" in prompts(loop)[1]
    assert log_of(registry).get_run(run.id).status is RunStatus.DONE


@pytest.mark.usefixtures("frontend")
def test_a_failing_lock_command_blocks_once_and_every_note_waits_for_the_agent(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
) -> None:
    loop, _ = make_loop(
        [transcripts.implement(UNPINNED), transcripts.implement({"b.py": "y = 1\n"})],
        [transcripts.review("approve")],
    )
    configure_retries(projects_dir, 0)
    run = run_once(loop)
    commit(worktree_of(repo), MANIFEST, PINNED[MANIFEST], "pinned by hand")
    configure(
        projects_dir,
        lock=fake_tool_cmd("echo-fail", "registry unreachable"),
        merge_policy__new_dependencies="allow",
    )
    configure_retries(projects_dir, 3)
    log = log_of(registry)
    for number, note in enumerate(("the first note", "the second note"), start=2):
        loop.unblock("demo", "T01", note)
        loop.wait("demo")
        attempts = log.list_attempts(run.id)
        assert len(attempts) == number  # one attempt, no retry of it
        assert attempts[-1].never_started and attempts[-1].failure is None
        reason = log.get_run(run.id).reason or ""
        assert "registry unreachable" in reason and "No agent was started" in reason
        assert "no progress" not in reason
    assert len(prompts(loop)) == 1

    configure(projects_dir, lock=lock_command(), merge_policy__new_dependencies="allow")
    loop.unblock("demo", "T01", "the third note")
    loop.wait("demo")

    assert log.get_run(run.id).status is RunStatus.DONE, log.get_run(run.id).reason
    prompt = prompts(loop)[1]
    assert all(f"the {which} note" in prompt for which in ("first", "second", "third"))
    assert MESSAGE in prompt  # why the last attempt with an agent went back


def test_a_missing_lock_command_before_the_agent_still_blocks(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
    frontend: None,
) -> None:
    loop, _ = make_loop([transcripts.implement(UNPINNED)])
    configure_retries(projects_dir, 0)
    run = run_once(loop)
    commit(worktree_of(repo), MANIFEST, PINNED[MANIFEST], "pinned by hand")
    configure(projects_dir, merge_policy__new_dependencies="allow")
    loop.unblock("demo", "T01", "carry on")
    loop.wait("demo")

    log = log_of(registry)
    assert "declares no commands.lock" in (log.get_run(run.id).reason or "")
    assert log.list_attempts(run.id)[-1].never_started


@pytest.mark.usefixtures("frontend")
def test_a_wait_for_approval_before_the_agent_stays_a_wait(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
) -> None:
    loop, _ = make_loop([transcripts.implement(UNPINNED)])
    configure_retries(projects_dir, 0)
    run = run_once(loop)
    commit(worktree_of(repo), MANIFEST, PINNED[MANIFEST], "pinned by hand")
    configure(projects_dir, lock=lock_command(), merge_policy__new_dependencies="approve")
    loop.unblock("demo", "T01", "carry on")
    loop.wait("demo")

    assert log_of(registry).get_run(run.id).status is RunStatus.AWAITING_APPROVAL


def test_an_attempt_without_an_agent_uses_no_retry_and_no_place_in_the_round(
    registry: RunRegistry,
) -> None:
    log = log_of(registry)
    run = log.start_run("T01")

    def attempt(kind: AttemptKind, tokens: int) -> None:
        started = log.start_attempt(run.id, kind)
        log.record_usage(started.id, tokens, 0, None)
        log.finish_attempt(started.id, AttemptStatus.ERROR)

    attempt(AttemptKind.INITIAL, 10)
    attempt(AttemptKind.GATE_RETRY, 0)
    attempt(AttemptKind.GATE_RETRY, 10)
    assert retries_used(log, run.id, AttemptKind.GATE_RETRY) == 1
    assert [a.number for a in this_round(log.list_attempts(run.id))] == [1, 3]
    attempt(AttemptKind.PR_CHANGES, 0)
    assert this_round(log.list_attempts(run.id)) == []  # a new round, nothing used yet

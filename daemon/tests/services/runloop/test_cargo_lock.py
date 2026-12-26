"""A ``Cargo.lock`` that cargo rewrote while the agent worked costs no attempt, and nothing of
it stays (T128)."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from spoolhq.services.projects import load_project
from spoolhq.services.runloop.cargo_lock import put_back
from spoolhq.services.runloop.lock_commits import SPOOLHQ_AUTHOR
from spoolhq.services.runloop.reviewing import spoolhq_lockfiles
from spoolhq.services.runs import AttemptKind, EventKind, RunRegistry, RunStatus
from spoolhq.services.stack import Setup
from tests.conftest import fake_tool_cmd, run_git
from tests.services.runloop.conftest import LoopFactory, Transcripts
from tests.services.runloop.test_locking import commit, commit_of, configure, worktree_of
from tests.services.runloop.test_machine import log_of, phases, run_once

pytestmark = pytest.mark.integration  # real git and a real lock subprocess

LOCK = "Cargo.lock"
CRATE = '[package]\nname = "app"\nversion = "0.1.0"\n'
SHARED = {"shared/Cargo.toml": '[package]\nname = "shared"\nversion = "0.1.0"\n'}
WITH_SHARED = f'{CRATE}\n[dependencies]\nshared = {{ path = "shared" }}\n'


def lock_events(registry: RunRegistry, run_id: int) -> list[dict[str, Any]]:
    events = log_of(registry).events_since(0, run_id=run_id, limit=10_000)
    return [event.payload for event in events if event.kind is EventKind.ATTEMPT_LOCK]


@pytest.fixture
def crate(repo: Path, project: Path, projects_dir: Path) -> Path:
    commit(repo, "Cargo.toml", CRATE, "manifest")
    commit(repo, LOCK, "main's\n", "lockfile")
    for path, text in SHARED.items():
        commit(repo, path, text, "shared crate")
    configure(projects_dir, lock=fake_tool_cmd("write", LOCK, "SpoolHQ's\n"))
    return repo


def test_with_a_changed_manifest_the_attempt_goes_on_with_spoolhqs_lockfile(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, crate: Path
) -> None:
    changed = {"Cargo.toml": WITH_SHARED, LOCK: "cargo's\n", "hello.py": "x = 1\n"}
    loop, gates = make_loop([transcripts.implement(changed)], [transcripts.review("approve")])

    run = run_once(loop)

    log = log_of(registry)
    assert log.get_run(run.id).status is RunStatus.DONE
    [attempt] = log.list_attempts(run.id)
    assert attempt.failure is None and len(gates.calls) == 1
    back, locked = lock_events(registry, run.id)
    assert (back["status"], back["files"]) == ("cargo_restored", [LOCK])
    author, subject, files = commit_of(crate, back["commit"])
    assert (author, files) == (SPOOLHQ_AUTHOR, [LOCK])
    assert subject == "spool: T01 attempt 1 · Cargo.lock put back by SpoolHQ"
    assert run_git(crate, "show", f"{back['commit']}:{LOCK}") == "main's\n"
    assert (locked["status"], locked["files"]) == ("locked", [LOCK])
    assert attempt.lock == locked
    assert run_git(crate, "show", f"{locked['commit']}:{LOCK}") == "SpoolHQ's\n"
    # The reviewer is told the lockfile is SpoolHQ's, although an agent's commit touched it.
    review = loop.agents.reviewer.calls[0][0]  # type: ignore[union-attr]
    assert "SpoolHQ" in next(line for line in review.splitlines() if LOCK in line)


def test_without_a_changed_manifest_the_file_is_as_before(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, crate: Path
) -> None:
    changed = {LOCK: "cargo's\n", "hello.py": "x = 1\n"}
    loop, _ = make_loop([transcripts.implement(changed)], [transcripts.review("approve")])

    run = run_once(loop)

    log = log_of(registry)
    assert log.get_run(run.id).status is RunStatus.DONE
    [attempt] = log.list_attempts(run.id)
    record = attempt.lock or {}
    assert record["status"] == "cargo_restored"
    assert run_git(crate, "diff", "--name-only", "main", record["commit"]).split() == ["hello.py"]
    assert "lock" in phases(log, run.id)


def test_beside_another_edited_lockfile_the_attempt_is_sent_back_for_that_one_only(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    crate: Path,
    projects_dir: Path,
) -> None:
    commit(crate, "uv.lock", "main's\n", "lockfile")
    configure(projects_dir, limits__gate_retries=0)
    loop, gates = make_loop([transcripts.implement({LOCK: "cargo's\n", "uv.lock": "forged\n"})])

    run = run_once(loop)

    [attempt] = log_of(registry).list_attempts(run.id)
    assert attempt.failure is not None and attempt.failure["class"] == "lockfile_edited"
    assert attempt.failure["failed"] == ["uv.lock"]
    assert gates.calls == []
    for name in (LOCK, "uv.lock"):
        assert (worktree_of(crate) / name).read_text(encoding="utf-8") == "main's\n"


@pytest.mark.parametrize("setup", [False, True])
def test_the_first_one_costs_no_attempt(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    project: Path,
    projects_dir: Path,
    setup: bool,
) -> None:
    """``cargo test`` made it: SpoolHQ removes it and writes its own (T131)."""
    configure(projects_dir, lock=fake_tool_cmd("write", LOCK, "SpoolHQ's\n"))
    if setup:
        text = Setup(ticket="T01", languages=("rust",), dependencies={"rust": ()}).model_dump_json()
        (project / ".spoolhq" / "setup.json").write_text(text, encoding="utf-8")
    files = {
        "hello.py": "x = 1\n",
        "Cargo.toml": CRATE,
        "crates/a/Cargo.lock": "cargo's\n",
        LOCK: "cargo's\n",
    }
    loop, _ = make_loop([transcripts.implement(files)], [transcripts.review("approve")])

    run = run_once(loop)

    log = log_of(registry)
    assert log.get_run(run.id).status is RunStatus.DONE
    [attempt] = log.list_attempts(run.id)
    assert attempt.failure is None
    back, locked = lock_events(registry, run.id)
    assert (back["status"], back["files"]) == ("cargo_restored", [LOCK, "crates/a/Cargo.lock"])
    author, _, files_back = commit_of(repo, back["commit"])
    assert (author, files_back) == (SPOOLHQ_AUTHOR, [LOCK, "crates/a/Cargo.lock"])
    assert (locked["status"], locked["files"]) == ("locked", [LOCK])
    assert commit_of(repo, locked["commit"])[0] == SPOOLHQ_AUTHOR
    assert run_git(repo, "show", f"{locked['commit']}:{LOCK}") == "SpoolHQ's\n"


def test_the_first_one_is_locked_without_a_changed_manifest_too(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    projects_dir: Path,
) -> None:
    commit(repo, "Cargo.toml", CRATE, "manifest")
    configure(projects_dir, lock=fake_tool_cmd("write", LOCK, "SpoolHQ's\n"))
    loop, _ = make_loop(
        [transcripts.implement({LOCK: "cargo's\n"})], [transcripts.review("approve")]
    )
    run = run_once(loop)
    [attempt] = log_of(registry).list_attempts(run.id)
    assert attempt.lock is not None and attempt.lock["parts"] == ["no Cargo.lock yet"]
    assert attempt.lock["status"] == "locked"


# --- one attempt's commits, without a run ---------------------------------------------


@pytest.fixture
def ctx(crate: Path, projects_dir: Path, registry: RunRegistry) -> Any:
    base = run_git(crate, "rev-parse", "HEAD").strip()
    run_git(crate, "checkout", "-q", "-b", "ticket")
    return SimpleNamespace(
        ticket_id="T01",
        run_log=log_of(registry),
        project=load_project("demo", projects_dir=projects_dir),
        worktree=SimpleNamespace(path=crate, base_sha=base),
        phase=lambda *args: None,
    )


def attempt_of(ctx: Any) -> Any:
    run = ctx.run_log.start_run("T01")
    return ctx.run_log.start_attempt(run.id, AttemptKind.INITIAL)


def test_a_deleted_one_is_left_to_the_guard(ctx: Any) -> None:
    repo = ctx.worktree.path
    start = run_git(repo, "rev-parse", "HEAD").strip()
    run_git(repo, "rm", "-q", LOCK)
    run_git(repo, "commit", "-q", "-m", "gone")
    assert put_back(ctx, attempt_of(ctx), start) == []
    assert not (repo / LOCK).exists()


def test_after_a_merge_mains_newer_lockfile_is_kept(ctx: Any) -> None:
    repo = ctx.worktree.path
    commit(repo, "hello.py", "x = 1\n", "work")
    start = run_git(repo, "rev-parse", "HEAD").strip()
    run_git(repo, "checkout", "-q", "main")
    commit(repo, LOCK, "main's newer\n", "relocked")
    run_git(repo, "checkout", "-q", "ticket")
    run_git(repo, "merge", "-q", "--no-edit", "main")
    commit(repo, LOCK, "cargo's\n", "attempt")

    assert put_back(ctx, attempt_of(ctx), start) == [LOCK]
    assert run_git(repo, "show", f"HEAD:{LOCK}") == "main's newer\n"


def test_only_what_was_put_back_stops_counting_as_the_agents(ctx: Any) -> None:
    repo = ctx.worktree.path
    start = run_git(repo, "rev-parse", "HEAD").strip()
    commit(repo, LOCK, "cargo's\n", "attempt 1")
    put_back(ctx, attempt_of(ctx), start)
    commit(repo, LOCK, "forged\n", "attempt 2")
    assert spoolhq_lockfiles(ctx, (LOCK,)) == ()
    run_git(repo, "reset", "-q", "--hard", "HEAD~1")
    assert spoolhq_lockfiles(ctx, (LOCK,)) == (LOCK,)

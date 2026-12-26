"""Which lockfile changes are SpoolHQ's own, and that the review never counts them."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from spoolhq.services.projects import load_project
from spoolhq.services.runloop.lock_commits import SPOOLHQ_AUTHOR
from spoolhq.services.runloop.reviewing import spoolhq_lockfiles
from spoolhq.services.runs import AttemptKind, RunRegistry, RunStatus, record_lock
from tests.conftest import run_git
from tests.services.runloop.conftest import PASSING, LoopFactory, Transcripts, failing
from tests.services.runloop.test_locking import (
    LOCK,
    MANIFEST,
    commit,
    configure,
    configure_retries,
    lock_command,
    package,
)
from tests.services.runloop.test_machine import log_of, run_once

pytestmark = pytest.mark.integration  # real git and a real lock subprocess

ADDED = {MANIFEST: package(**{"left-pad": "1.3.0"}), "hello.py": "x = 1\n"}
WHY = "the ticket says not to edit it"
DROPPED = f"scope finding dropped: {LOCK} was written by SpoolHQ's lock step"


@pytest.fixture
def locking(repo: Path, project: Path, projects_dir: Path) -> None:
    """T01 forbids editing the lockfile; a dependency is locked without asking a person."""
    commit(repo, MANIFEST, package(), "manifest")
    commit(repo, LOCK, "lockfileVersion: '9.0'\n", "lockfile")
    configure(projects_dir, lock=lock_command(), merge_policy__new_dependencies="allow")
    path = project / "tickets" / "T01-say-hello.md"
    text = path.read_text(encoding="utf-8")
    scope = "## Scope\nAdd left-pad. Do not edit the lockfile.\n"
    path.write_text(text.replace("## Scope\n", scope), encoding="utf-8")


def last_review(project: Path) -> dict[str, Any]:
    path = sorted((project / "runs" / "T01").glob("*/review.json"))[-1]
    found: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return found


@pytest.mark.usefixtures("locking")
def test_a_finding_on_the_lockfile_spoolhq_committed_is_dropped(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, project: Path
) -> None:
    review = transcripts.review("", scope={LOCK: WHY})
    loop, _ = make_loop([transcripts.implement(ADDED)], [review])

    run = run_once(loop)

    assert log_of(registry).get_run(run.id).status is RunStatus.DONE
    stored = last_review(project)
    assert (stored["verdict"], stored["scope_findings"]) == ("approved", [])
    assert stored["ignored"] == [DROPPED]
    [(prompt, _)] = loop.agents.reviewer.calls  # type: ignore[attr-defined]
    assert f"SpoolHQ's lock step wrote and committed `{LOCK}` from the manifests" in prompt


@pytest.mark.usefixtures("locking")
def test_a_finding_on_the_manifest_still_counts(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    project: Path,
) -> None:
    configure(
        projects_dir,
        lock=lock_command(),
        merge_policy__new_dependencies="allow",
        limits__review_retries=0,
    )
    review = transcripts.review("", scope={MANIFEST: "left-pad isn't needed", LOCK: WHY})
    loop, _ = make_loop([transcripts.implement(ADDED)], [review])

    run = run_once(loop)

    assert log_of(registry).get_run(run.id).status is RunStatus.BLOCKED
    stored = last_review(project)
    assert stored["verdict"] == "changes_requested"
    assert [finding["file"] for finding in stored["scope_findings"]] == [MANIFEST]


@pytest.mark.usefixtures("locking")
@pytest.mark.parametrize("unblocked", [False, True])
def test_a_lock_commit_of_an_earlier_attempt_is_still_spoolhqs(
    unblocked: bool,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    project: Path,
) -> None:
    """The second attempt locks nothing new, so its own record names no commit."""
    if unblocked:
        configure_retries(projects_dir, 0)
    loop, _ = make_loop(
        [transcripts.implement(ADDED), transcripts.implement({"hello.py": "x = 2\n"})],
        [transcripts.review("", scope={LOCK: WHY})],
        gates=[failing("tests/t.py::test_a"), PASSING],
    )
    run = run_once(loop)
    log = log_of(registry)
    if unblocked:
        assert log.get_run(run.id).status is RunStatus.BLOCKED
        loop.unblock("demo", "T01", "carry on")
        loop.wait("demo")

    assert log.list_runs(ticket_id="T01")[0].status is RunStatus.DONE
    assert last_review(project)["ignored"] == [DROPPED]


# --- which commits count --------------------------------------------------------------


@pytest.fixture
def ctx(repo: Path, projects_dir: Path, registry: RunRegistry) -> Any:
    """A ticket branch off a main that has a lockfile, with nothing on it yet."""
    commit(repo, LOCK, "v1\n", "lockfile")
    base = run_git(repo, "rev-parse", "HEAD").strip()
    run_git(repo, "checkout", "-q", "-b", "ticket")
    return SimpleNamespace(
        ticket_id="T01",
        run_log=log_of(registry),
        project=load_project("demo", projects_dir=projects_dir),
        worktree=SimpleNamespace(path=repo, base_sha=base),
    )


def commit_lock(ctx: Any, text: str, *extra: str) -> str:
    """A commit with SpoolHQ's author changing the lockfile, and the ``extra`` files."""
    repo = ctx.worktree.path
    for path in (LOCK, *extra):
        (repo / path).write_text(text, encoding="utf-8")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", f"--author={SPOOLHQ_AUTHOR}", "-m", "lockfiles by SpoolHQ")
    return run_git(repo, "rev-parse", "HEAD").strip()


def record(ctx: Any, *commits: str, ticket: str = "T01") -> None:
    """One finished run of ``ticket`` whose only attempt recorded ``commits``, in order."""
    run = ctx.run_log.start_run(ticket)
    attempt = ctx.run_log.start_attempt(run.id, AttemptKind.INITIAL)
    for sha in commits:
        record_lock(ctx.run_log, attempt, {"status": "locked", "files": [LOCK], "commit": sha})
    ctx.run_log.finish_attempt(attempt.id, "error")
    ctx.run_log.set_run_status(run.id, RunStatus.BLOCKED, "blocked")


def test_records_of_every_run_count_and_so_do_overwritten_ones(ctx: Any) -> None:
    """Recovering an install records a restore and a lock on one attempt, which keeps only
    the last."""
    first, second, third = (commit_lock(ctx, text) for text in ("v2\n", "v3\n", "v4\n"))
    record(ctx, first, second)
    assert spoolhq_lockfiles(ctx, (LOCK,)) == ()
    record(ctx, third)
    assert spoolhq_lockfiles(ctx, (LOCK,)) == (LOCK,)


def test_an_unrecorded_commit_counts_whoever_its_author_is(ctx: Any) -> None:
    sha = commit_lock(ctx, "v2\n")
    assert spoolhq_lockfiles(ctx, (LOCK,)) == ()
    record(ctx, sha, ticket="T02")  # another ticket's record says nothing about this one
    assert spoolhq_lockfiles(ctx, (LOCK,)) == ()


def test_one_unrecorded_commit_beside_a_recorded_one_is_enough(ctx: Any) -> None:
    record(ctx, commit_lock(ctx, "v2\n"))
    assert spoolhq_lockfiles(ctx, (LOCK,)) == (LOCK,)
    commit_lock(ctx, "forged\n")
    assert spoolhq_lockfiles(ctx, (LOCK,)) == ()


def test_a_lockfile_renamed_away_by_an_unrecorded_commit_counts(ctx: Any) -> None:
    record(ctx, commit_lock(ctx, "v2\n"))
    run_git(ctx.worktree.path, "mv", LOCK, "old.txt")
    run_git(ctx.worktree.path, "commit", "-q", "-m", "work")
    assert spoolhq_lockfiles(ctx, (LOCK, "old.txt")) == ()


@pytest.mark.parametrize("locked", [False, True])
def test_mains_lockfile_brought_in_by_a_merge_changes_nothing(ctx: Any, locked: bool) -> None:
    repo, other = ctx.worktree.path, "backend/uv.lock"
    if locked:
        record(ctx, commit_lock(ctx, "v2\n"))
    else:
        commit_lock(ctx, "v2\n")
    run_git(repo, "checkout", "-q", "main")
    commit(repo, other, "main's\n", "main locked")
    run_git(repo, "checkout", "-q", "ticket")
    run_git(repo, "merge", "-q", "--no-edit", "main")
    assert spoolhq_lockfiles(ctx, (LOCK, other)) == ((LOCK,) if locked else ())


def test_only_lockfiles_are_ever_spoolhqs(ctx: Any) -> None:
    record(ctx, commit_lock(ctx, "v2\n", "hello.py"))
    assert spoolhq_lockfiles(ctx, ("hello.py", LOCK)) == (LOCK,)


def test_what_cant_be_read_is_not_spoolhqs(ctx: Any, tmp_path: Path) -> None:
    record(ctx, commit_lock(ctx, "v2\n"))
    ctx.worktree = SimpleNamespace(path=tmp_path, base_sha=ctx.worktree.base_sha)  # no repository
    assert spoolhq_lockfiles(ctx, (LOCK,)) == ()

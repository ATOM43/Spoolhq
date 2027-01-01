"""The bug proof, the last gate of a bug's ticket (T146): its tests run on the code without the
fix, where one has to fail. A temporary worktree of the merge base gets the test files that the
branch changes, and the install and test commands run there as in the gates. Code says only what
the exit code and the names say; whether the failure shows the bug is the reviewer's to judge.
See ``docs/gates.md#bug-proof``."""

import dataclasses
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from spoolhq.core.ids import brief_kind
from spoolhq.services.gates import (
    BUG_PROOF,
    GATE_OK,
    BugProof,
    GateResult,
    GateRun,
    GateStatus,
    build_excerpt,
    clean,
    named_tests,
    run_gates,
)
from spoolhq.services.gates.rust_source import rust_tests
from spoolhq.services.gates.size import is_exempt
from spoolhq.services.git import (
    PROOF_WORKTREE,
    CommitFiles,
    GitError,
    detached_worktree,
    hides_plan,
    remove_path,
    run_git,
    run_git_bytes,
)
from spoolhq.services.projects import PLAN_DIR, plan_files, plan_in
from spoolhq.services.runloop.failing import REASON_CHARS, REASON_TESTS, shown
from spoolhq.services.runloop.guards import merge_base, ticket_changes
from spoolhq.services.runloop.lock_commits import is_lockfile
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.setup import setup_of
from spoolhq.services.runs import ArtifactName, Attempt, attempt_dir, attempt_files
from spoolhq.services.tickets import brief_text

LABEL = "bug proof"
LOG_DIR = "bug_proof"
"""``<attempt>/bug_proof/install.log`` and ``test.log``, apart from the gates' own."""
OUTPUT_CHARS = 4_000
MAX_TESTS = 100
NO_TEST = "No test is changed"
RUST_BESIDE_CODE = (
    "The only tests changed are Rust tests in files that hold other code too, so they can't be "
    "put on the old code"
)
PASSES = "The tests pass without the fix, so they don't show the bug"
NOT_YET = "Runs once install, lint and test pass"
SENT_BACK = (
    "SpoolHQ put the test files that you changed on the code without the fix and ran the tests "
    "there: {files}. Write a test that does what the report says and expects what should happen, "
    "so that it fails on that code. Use only what the code had before the fix: a function that "
    "the fix adds isn't there."
)


def for_bug(ctx: RunContext) -> bool:
    """Whether the ticket has this gate: its brief is a bug's and can be read, and it isn't the
    one that sets the project up."""
    brief = ctx.ticket.meta.feature
    return (
        brief is not None
        and brief_kind(brief) == "bug"
        and brief_text(plan_in(ctx.workspace), brief) is not None
        and setup_of(ctx) is None
    )


@dataclass(frozen=True)
class _Tests:
    """The test files the branch changes."""

    put: tuple[str, ...]
    moved: tuple[str, ...]
    """The old paths of renamed ones."""
    links: tuple[str, ...]
    """Changed links and submodules, which are never put there."""
    hash: str


def _changed_tests(ctx: RunContext, base: str) -> _Tests:
    settings = ctx.project.gates
    cases = f"{settings.acceptance_dir.strip('/')}/"

    def counts(path: str) -> bool:
        ours = path.startswith(cases) or is_lockfile(path) or bool(plan_files([path]))
        return not ours and is_exempt(path, settings.test_paths)

    args = ("diff", "--raw", "-z", "-M", "--no-abbrev", "--diff-filter=AMRT", base, "HEAD")
    fields = iter(run_git(args, ctx.worktree.path).check().stdout.split("\0"))
    put, moved, links, content = [], [], [], []
    for info in filter(None, fields):
        _, mode, _, blob, status = info.split(" ")
        old = new = next(fields)
        if status.startswith("R"):
            new = next(fields)
        if not counts(new):
            continue
        if not mode.startswith("100"):
            links.append(new)
            continue
        put.append(new)
        content.append([new, mode, blob])
        if old != new and counts(old):
            moved.append(old)
    digest = hashlib.sha256(json.dumps([content, moved, links]).encode()).hexdigest()
    return _Tests(tuple(put), tuple(moved), tuple(links), digest)


def _tests_beside_code(ctx: RunContext) -> bool:
    """Whether the ticket adds lines to the tests of a Rust source file."""
    files = CommitFiles(ctx.worktree.path, "HEAD")
    for change in ticket_changes(ctx):
        if change.path.endswith(".rs") and not change.deleted:
            tests = rust_tests(files.read(change.path) or "")
            # shortcut: any line added below the first test counts; fine for a reason's wording.
            if tests and any(number >= tests[0].line for number, _ in change.added):
                return True
    return False


def _put(ctx: RunContext, tree: Path, tests: _Tests, head: str) -> None:
    """Write the files into ``tree`` as they are at ``head``. Git does it: it replaces a link on
    the way instead of following it, and refuses a path that leaves the worktree."""
    if hides_plan(ctx.worktree.path):  # nor do the gates see it
        remove_path(tree / PLAN_DIR)
    for path in tests.moved:
        (tree / path).unlink(missing_ok=True)
    args = ("--literal-pathspecs", "checkout", "--ignore-skip-worktree-bits", head)
    names = "\0".join(tests.put).encode()
    run_git_bytes([*args, "--pathspec-from-file=-", "--pathspec-file-nul"], tree, stdin=names)


def _names(names: tuple[str, ...]) -> str:
    more = len(names) - REASON_TESTS
    text = ", ".join(shown(name, REASON_CHARS) for name in names[:REASON_TESTS])
    return f"{text} and {more} more" if more > 0 else text


def _judged(run: GateRun, put: tuple[str, ...]) -> tuple[BugProof, GateResult]:
    """What the two commands did on the old code, and the one that decided it."""
    found = {result.name: result for result in run.results}
    unclear, broke = GateStatus.NOT_CHECKED, {GateStatus.TIMED_OUT: "timed out"}
    broke |= {GateStatus.ERROR: "can't start", GateStatus.SKIPPED: "isn't set"}
    if (install := found["install"]).status not in GATE_OK:
        how = broke.get(install.status, "fails")
        return BugProof(unclear, f"The install command {how} on the old code"), install
    test = found["test"]
    if test.status is GateStatus.PASSED:
        return BugProof(GateStatus.FAILED, PASSES), test
    if test.status is not GateStatus.FAILED:
        return BugProof(unclear, f"The test command {broke[test.status]} on the old code"), test
    names = named_tests(_log(test))
    if names:
        fail = "1 test fails" if len(names) == 1 else f"{len(names)} tests fail"
        reason = f"{fail} without the fix: {_names(names)}"
        return BugProof(GateStatus.PASSED, reason, tests=names[:MAX_TESTS]), test
    # By the path's end: a test command that works in a subfolder names files from there.
    if whole := tuple(
        name for name in test.failing_tests if any(f"/{path}".endswith(f"/{name}") for path in put)
    ):
        reason = f"The tests can't be run on the old code: {_names(whole)} can't be loaded"
        return BugProof(unclear, reason), test
    return BugProof(unclear, "The test command fails on the old code but names no test"), test


def _log(result: GateResult) -> str:
    if result.log_path is None:
        return result.excerpt
    return clean(result.log_path.read_bytes().decode("utf-8", errors="replace"))


def stored(ctx: RunContext, attempt: Attempt) -> BugProof | None:
    """The attempt's kept result; None without one, or when it can't be read."""
    path = attempt_files(ctx.workspace, attempt).get(ArtifactName.GATES.value)
    if path is None:
        return None
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))["bug_proof"]
        lists = {name: tuple(data[name]) for name in ("put", "tests", "key")}
        return BugProof(**{**data, **lists, "status": GateStatus(data["status"])})
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _earlier(ctx: RunContext, attempt: Attempt, key: tuple[str, ...]) -> BugProof | None:
    for one in reversed(ctx.run_log.list_attempts(ctx.run.id)):
        if (proof := stored(ctx, one)) is not None and proof.key == key:
            source = proof.taken_from or one.number
            if source == attempt.number:  # its gates ran again, after the formatter
                return proof
            return dataclasses.replace(proof, taken_from=source, duration_s=0.0)
    return None


def prove(ctx: RunContext, attempt: Attempt) -> BugProof | None:
    """Run the branch's tests on the code without the fix; None when the run was stopped, whose
    result says nothing. SandboxError like any other gate."""
    base = merge_base(ctx)
    tests = _changed_tests(ctx, base)
    left = f"; left out, since a link isn't followed: {_names(tests.links)}" if tests.links else ""
    if not tests.put:
        beside = not tests.links and _tests_beside_code(ctx)
        return BugProof(GateStatus.NOT_CHECKED, (RUST_BESIDE_CODE if beside else NO_TEST) + left)
    commands = {name: getattr(ctx.project.commands, name) or "" for name in ("install", "test")}
    key = (base, tests.hash, commands["install"], commands["test"])
    if earlier := _earlier(ctx, attempt, key):
        return earlier
    cancel = ctx.flags.cancel
    if cancel.is_set():
        return None
    head = run_git(("rev-parse", "HEAD"), ctx.worktree.path).check().stdout.strip()
    try:
        place = ctx.worktrees.path_for(PROOF_WORKTREE)
        with detached_worktree(ctx.worktrees.repo, place, base) as tree:
            _put(ctx, tree, tests, head)
            run = run_gates(
                tree,
                commands,
                ctx.project.gates.command_timeouts(),
                attempt_dir(ctx.workspace, attempt) / LOG_DIR,
                sandbox=ctx.sandbox,
                log_root=ctx.workspace.resolve(),
                cancel=cancel,
            )
    except (GitError, OSError) as exc:
        reason = f"The old code can't be set up for the tests: {shown(str(exc))}"
        return BugProof(GateStatus.NOT_CHECKED, reason + left, put=tests.put)
    if cancel.is_set():
        return None
    proof, decided = _judged(run, tests.put)
    log = decided.log_path
    return dataclasses.replace(
        proof,
        reason=proof.reason + left,
        put=tests.put,
        output=build_excerpt(_log(decided), OUTPUT_CHARS, slack=1.0),
        log=log.relative_to(ctx.workspace.resolve()).as_posix() if log else "",
        duration_s=sum(result.duration_s for result in run.results),
        key=key,
    )


def reason(proof: BugProof) -> str:
    if proof.taken_from is None:
        return proof.reason
    return f"{proof.reason} (as in attempt {proof.taken_from}: nothing it depends on changed)"


def row(proof: BugProof) -> GateResult:
    """The proof among the gates' results. Its tests aren't in ``failing_tests``: they pass on
    the branch."""
    failed = proof.status is GateStatus.FAILED
    parts = [reason(proof)]
    if failed:
        parts.append(SENT_BACK.format(files=_names(proof.put)))
    else:
        parts += [proof.output, f"[full log: {proof.log}]" if proof.log else ""]
    return GateResult(
        name=BUG_PROOF,
        command=LABEL,
        status=proof.status,
        exit_code=None,
        duration_s=proof.duration_s,
        excerpt="\n\n".join(filter(None, parts)),
        failing_tests=(),
        output_lines=0,
        output_truncated=False,
        log_path=None,
        # The same files passing again is no progress, whatever the text says.
        detail=proof.key[1] if failed else "",
    )


def due(run: GateRun) -> bool:
    """Whether the branch's own install, lint and test passed."""
    status = {result.name: result.status for result in run.results}
    fine = all(status.get(name, GateStatus.SKIPPED) in GATE_OK for name in ("install", "lint"))
    return fine and status.get("test") is GateStatus.PASSED

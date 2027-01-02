"""The gates step of an attempt: the command gates, then the gates the run loop adds
(the app shell, acceptance, file size, test guard, secret scan, bug proof), and the merge's
event, which carries the coverage that landed. See ``docs/gates.md``."""

import dataclasses
import json
from collections.abc import Callable, Collection
from functools import partial
from pathlib import Path
from typing import Any

from spoolhq.services.gates import (
    ACCEPTANCE,
    BUG_PROOF,
    BugProof,
    Coverage,
    GateResult,
    GateRun,
    GateStatus,
    Unsandboxed,
    check_file_sizes,
    check_tests,
    check_ui_shell,
    high_entropy_values,
    is_under,
    read_total,
    scan_secrets,
)
from spoolhq.services.git import CommitFiles, run_git
from spoolhq.services.projects.commands_check import record_checks
from spoolhq.services.runloop import bug_proof
from spoolhq.services.runloop.acceptance_gate import acceptance_gate
from spoolhq.services.runloop.failing import gate_results
from spoolhq.services.runloop.gitlink import sweep, swept_status
from spoolhq.services.runloop.guards import merge_base, off_limits, ticket_changes
from spoolhq.services.runloop.model import RunContext, record_phase, record_step
from spoolhq.services.runloop.pages import due_ui
from spoolhq.services.runloop.withdrawals import LISTED, run_withdrawn
from spoolhq.services.runs import (
    COVERAGE,
    MARK,
    MARK_BEFORE,
    ArtifactName,
    Attempt,
    EventKind,
    RunLog,
    attempt_dir,
    attempt_files,
    coverage_mark,
    has_merged,
    mark_move,
    merged_totals,
    redact_attempt,
    write_artifact,
)


def clear_report(ctx: RunContext) -> bool:
    """Delete the configured coverage report in the run's worktree, so one that is there
    after the gates was written by them, not left over or planted. False when that can't be
    said: none is configured, git tracks it, its folder is outside the worktree, or it can't
    be deleted. A symlink is removed, never its target."""
    report = ctx.project.gates.coverage_report
    if report is None:
        return False
    try:
        root = ctx.worktree.path.resolve()
        path = root / report
        folder = path.parent.resolve()  # git doesn't look through a symlinked folder
        if not folder.is_relative_to(root):
            return False
        target = folder / path.name
        # icase: on macOS and Windows another spelling is the same file.
        spec = f":(icase,literal){target.relative_to(root).as_posix()}"
        if run_git(("ls-files", "-z", "--", spec), root).check().stdout:
            return False
        target.unlink(missing_ok=True)
    except (OSError, RuntimeError):  # RuntimeError: a symlink loop, before Python 3.13
        return False
    return True


def offered_report(ctx: RunContext, changed: Collection[str]) -> str | None:
    """The coverage report the reviewer may cite, or None. One in the change (a ticket that
    stops tracking it) is evidence like any other changed file, so it isn't offered."""
    return None if ctx.coverage_report in changed else ctx.coverage_report


def _coverage(ctx: RunContext, commands: GateRun) -> Coverage:
    settings = ctx.project.gates
    report = settings.coverage_report
    check = Coverage(tolerance=settings.coverage_tolerance, floor=settings.coverage_floor)
    if report is None:
        note = "Coverage not compared: no gates.coverage_report in project.yaml"
        return dataclasses.replace(check, note=note)
    mark = coverage_mark(ctx.run_log, settings.coverage_window)
    check = dataclasses.replace(check, mark=mark.value, merges=mark.merges)
    test = next((r for r in commands.results if r.name == "test"), None)
    if test is None or test.status is not GateStatus.PASSED:
        return dataclasses.replace(check, note="Coverage not compared: the test gate didn't pass")
    total = read_total(ctx.worktree.path, report)
    if total is None and (check.mark is not None or check.floor > 0):
        problem = f"Coverage report {report} wasn't written; the test command must write it"
        return dataclasses.replace(check, problem=problem)
    if total is None:
        note = f"Coverage not compared: {report} is missing or unreadable"
        return dataclasses.replace(check, note=note)
    return dataclasses.replace(check, total=total)


def builtin_gates(
    ctx: RunContext, commands: GateRun
) -> tuple[tuple[GateResult, ...], Coverage, set[str]]:
    """The ticket's acceptance cases, then the built-in gates' results on its diff; its
    coverage check, and the high-entropy values the secret scan found (to redact from
    the attempt's records)."""
    acceptance = acceptance_gate(ctx, commands)
    sweep(ctx)  # its cases run the app
    settings = ctx.project.gates
    changes = ticket_changes(ctx)
    # The implementer couldn't shorten these, so a failure would repeat until the ticket blocks.
    start = CommitFiles(ctx.worktree.path, merge_base(ctx))
    fixed = off_limits(start, ctx.project, ctx.notes_home)
    sizes = check_file_sizes(
        ctx.worktree.path,
        [(c.path, c.before) for c in changes if not c.deleted and not is_under(c.path, fixed)],
        settings.max_file_lines,
        settings.max_file_lines_exempt,
    )
    coverage = _coverage(ctx, commands)
    done_when = [item.text for item in ctx.ticket.done_when]
    guard = check_tests(
        ctx.worktree.path,
        changes,
        settings.test_paths,
        done_when,
        coverage,
        ctx.ticket.meta.allow_deletions,
    )
    secrets = scan_secrets(changes, settings.secret_scan_allow)
    found = set()
    if secrets.status is GateStatus.FAILED:
        found = high_entropy_values(changes, settings.secret_scan_allow)
    return (acceptance, sizes, guard, secrets), coverage, found


def _landed_coverage(run_log: RunLog, run_id: int) -> float | None:
    """The coverage total of the gates that landed."""
    attempts = run_log.list_attempts(run_id)
    if not attempts:
        return None
    path = attempt_files(attempts[-1].workspace, attempts[-1]).get(ArtifactName.GATES.value)
    if path is None:
        return None
    try:
        total = json.loads(path.read_text(encoding="utf-8")).get("coverage")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(total, int | float) or isinstance(total, bool):
        return None
    return float(total)


def record_merge(
    run_log: RunLog, run_id: int, ticket_id: str, payload: dict[str, Any], window: int
) -> None:
    """Append the merge's ``integrate`` event with the run's withdrawn acceptance cases, if
    any, the coverage that landed and, when that moves the high-water mark (a new best, or
    an old one leaving the window), the new mark and the one before. Safe to repeat: a
    merge counts once in the window."""
    if attempts := run_log.list_attempts(run_id):
        results = gate_results(run_log.workspace, attempts[-1])
        passed = [(r["name"], r["command"]) for r in results if r["status"] == "passed"]
        record_checks(run_log.workspace, passed=passed)  # they pass now, whatever a check said
    if has_merged(run_log, run_id):
        return
    if withdrawn := run_withdrawn(run_log, run_id):
        payload = {**payload, "withdrawn": [w.brief() for w in withdrawn[:LISTED]]}
        if len(withdrawn) > LISTED:
            payload["withdrawn_more"] = len(withdrawn) - LISTED
    if (total := _landed_coverage(run_log, run_id)) is not None:
        recent = merged_totals(run_log, window)
        before, after = max(recent, default=None), max([total, *recent][:window])
        payload = {**payload, COVERAGE: total}
        if after != before:
            payload |= {MARK: after, MARK_BEFORE: before}
    run_log.append_event(run_id, EventKind.INTEGRATE, payload)
    if move := mark_move(payload):
        record_phase(
            run_log, run_id, "coverage", f"{ticket_id} · coverage · high-water mark {move}"
        )


def _unchecked_cases(gate_run: GateRun) -> str | None:
    """The reason, when the acceptance gate ran cases but couldn't vouch for them (T96: the
    app ignored ``SPOOLHQ_DATA_DIR``). Having no cases at all is not this: it has no log."""
    for result in gate_run.results:
        if result.name == ACCEPTANCE and result.status is GateStatus.NOT_CHECKED:
            return result.excerpt.split("\n", 1)[0] if result.log_path is not None else None
    return None


def _with_proof(
    ctx: RunContext,
    attempt: Attempt,
    gate_run: GateRun,
    started: Callable[[str, tuple[GateResult, ...]], None],
    *,
    merging: bool,
) -> GateRun:
    """``gate_run`` with the bug proof, for a bug's ticket. Main moving changes nothing about
    it, so a merge keeps the one the attempt was approved with."""
    if not bug_proof.for_bug(ctx):
        return gate_run
    proof: BugProof | None
    if merging:
        proof = bug_proof.stored(ctx, attempt)
    elif not bug_proof.due(gate_run):
        proof = BugProof(GateStatus.SKIPPED, bug_proof.NOT_YET)
    else:
        started(BUG_PROOF, gate_run.results)
        proof = bug_proof.prove(ctx, attempt)
    if proof is None:
        return gate_run
    results = (*gate_run.results, bug_proof.row(proof))
    return dataclasses.replace(gate_run, results=results, bug_proof=proof)


def run_gates(ctx: RunContext, attempt: Attempt, label: str, *, merging: bool = False) -> GateRun:
    """``merging``: main moved, so the approved work is checked with it merged in."""
    commands = ctx.project.commands.model_dump()
    fresh = clear_report(ctx)
    due = due_ui(ctx.project, ctx.projects_dir, ctx.ticket)

    def started(name: str, done: tuple[GateResult, ...]) -> None:
        # The Run tab's rows so far; output waits for gates.json.
        rows = [
            {
                "name": r.name,
                "command": r.command,
                "status": r.status.value,
                "duration_ms": round(r.duration_s * 1000),
            }
            for r in done
        ]
        command = (name == "format" and commands.get("format_check")) or commands.get(name)
        command = bug_proof.LABEL if name == BUG_PROOF else command
        extra = {"gate": name, "command": command or "", "done": rows}
        record_step(ctx.run_log, ctx.run.id, "gates", "running", attempt, extra)

    gate_run = ctx.gates(
        ctx.worktree.path,
        commands,
        ctx.project.gates.command_timeouts(),
        attempt_dir(ctx.workspace, attempt),
        sandbox=ctx.sandbox,
        on_gate=started,
        log_root=ctx.workspace.resolve(),  # attempt_dir is resolved too
        smoke_enabled=ctx.project.gates.smoke.enabled,
        status=partial(swept_status, ctx),
        ui_pages=due.pages,
    )
    sweep(ctx)
    pages = check_ui_shell(due, gate_run, required=ctx.project.gates.smoke.ui_report)
    built_in, coverage, found = builtin_gates(ctx, gate_run)
    report = ctx.project.gates.coverage_report
    # A total means the test gate passed and the report could be read.
    written = fresh and coverage.total is not None
    ctx.coverage_report = Path(report).as_posix() if report and written else None
    gate_run = GateRun((*gate_run.results, pages, *built_in))
    gate_run = _with_proof(ctx, attempt, gate_run, started, merging=merging)
    tests = [name for result in gate_run.results for name in result.failing_tests]
    data = {
        "passed": gate_run.passed,
        "results": [dataclasses.asdict(result) for result in gate_run.results],
        "failures": list(gate_run.to_gate_failures()),
        "coverage": coverage.total,
        "coverage_check": coverage.record(),
        "sandbox": ctx.sandbox.record(),
    }
    if gate_run.bug_proof is not None:
        data["bug_proof"] = dataclasses.asdict(gate_run.bug_proof)
    write_artifact(attempt, ArtifactName.GATES, json.dumps(data, indent=2, default=str))
    redact_attempt(ctx.run_log, attempt, found)  # under the run lock this worker holds
    first = gate_run.first_failure
    unchecked = _unchecked_cases(gate_run)
    if first is None and unchecked is not None:
        text = f"? acceptance {unchecked}"
    elif first is None:
        text = "✓ passed"
    else:
        text = f"✗ {first.name}" + (f" ({len(set(tests))} failing)" if tests else "")
    proof = gate_run.bug_proof
    if first is None and proof is not None and proof.status is GateStatus.NOT_CHECKED:
        text += f" · ? bug proof: {bug_proof.reason(proof)}"
    if isinstance(ctx.sandbox, Unsandboxed):
        text += f" · no sandbox: {ctx.sandbox.reason}"
    ctx.phase("gates", f"{label} · gates · {text}", attempt)
    return gate_run

"""The gates step of an attempt: the command gates, then the gates the run loop adds
(acceptance, file size, test guard, secret scan), and the merge's event, which raises the
coverage high-water mark. See ``docs/gates.md``."""

import dataclasses
import json
from pathlib import Path
from typing import Any

from spoolhq.services.gates import (
    Coverage,
    GateResult,
    GateRun,
    GateStatus,
    check_file_sizes,
    check_tests,
    high_entropy_values,
    read_total,
    scan_secrets,
    stored_total,
)
from spoolhq.services.git import status_entries
from spoolhq.services.runloop.acceptance import acceptance_gate
from spoolhq.services.runloop.guards import ticket_changes
from spoolhq.services.runloop.model import RunContext, record_phase, record_step
from spoolhq.services.runs import (
    MARK,
    MARK_BEFORE,
    ArtifactName,
    Attempt,
    EventKind,
    RunLog,
    attempt_dir,
    attempt_files,
    coverage_mark,
    mark_rise,
    redact_attempt,
    write_artifact,
)


def high_water_mark(run_log: RunLog, workspace: Path) -> float | None:
    """The project's highest merged coverage; a project from before T73 starts at the
    total SpoolHQ last stored for main."""
    marks = [coverage_mark(run_log), stored_total(workspace)]
    return max((mark for mark in marks if mark is not None), default=None)


def _coverage(ctx: RunContext, commands: GateRun) -> Coverage:
    settings = ctx.project.gates
    report = settings.coverage_report
    check = Coverage(tolerance=settings.coverage_tolerance, floor=settings.coverage_floor)
    if report is None:
        note = "Coverage not compared: no gates.coverage_report in project.yaml"
        return dataclasses.replace(check, note=note)
    check = dataclasses.replace(check, mark=high_water_mark(ctx.run_log, ctx.workspace))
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
    settings = ctx.project.gates
    changes = ticket_changes(ctx)
    sizes = check_file_sizes(
        ctx.worktree.path,
        [(change.path, change.before) for change in changes if not change.deleted],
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


def _landed_coverage(run_log: RunLog, run_id: int) -> tuple[float, Path] | None:
    """The coverage total of the gates that landed, and its workspace."""
    attempts = run_log.list_attempts(run_id)
    if not attempts:
        return None
    workspace = attempts[-1].workspace
    path = attempt_files(workspace, attempts[-1]).get(ArtifactName.GATES.value)
    if path is None:
        return None
    try:
        total = json.loads(path.read_text(encoding="utf-8")).get("coverage")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(total, int | float) or isinstance(total, bool):
        return None
    return float(total), workspace


def record_merge(run_log: RunLog, run_id: int, ticket_id: str, payload: dict[str, Any]) -> None:
    """Append the merge's ``integrate`` event. Coverage above the high-water mark (or the
    first measured) raises it: the event carries the new mark and the one before."""
    if (landed := _landed_coverage(run_log, run_id)) is not None:
        total, workspace = landed
        mark = high_water_mark(run_log, workspace)
        if mark is None or total > mark:
            payload = {**payload, MARK: total, MARK_BEFORE: mark}
    run_log.append_event(run_id, EventKind.INTEGRATE, payload)
    if rise := mark_rise(payload):
        record_phase(
            run_log, run_id, "coverage", f"{ticket_id} · coverage · high-water mark {rise}"
        )


def run_gates(ctx: RunContext, attempt: Attempt, label: str) -> GateRun:
    commands = ctx.project.commands.model_dump()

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
        extra = {"gate": name, "command": command or "", "done": rows}
        record_step(ctx.run_log, ctx.run.id, "gates", "running", attempt, extra)

    gate_run = ctx.gates(
        ctx.worktree.path,
        commands,
        ctx.project.gates.command_timeouts(),
        attempt_dir(ctx.workspace, attempt),
        on_gate=started,
        log_root=ctx.workspace.resolve(),  # attempt_dir is resolved too
        smoke_enabled=ctx.project.gates.smoke.enabled,
        status=status_entries,
    )
    built_in, coverage, found = builtin_gates(ctx, gate_run)
    gate_run = GateRun((*gate_run.results, *built_in))
    tests = [name for result in gate_run.results for name in result.failing_tests]
    data = {
        "passed": gate_run.passed,
        "results": [dataclasses.asdict(result) for result in gate_run.results],
        "failures": list(gate_run.to_gate_failures()),
        "coverage": coverage.total,
        "coverage_check": coverage.record(),
    }
    write_artifact(attempt, ArtifactName.GATES, json.dumps(data, indent=2, default=str))
    redact_attempt(ctx.run_log, attempt, found)  # under the run lock this worker holds
    first = gate_run.first_failure
    if first is None:
        text = "✓ passed"
    else:
        text = f"✗ {first.name}" + (f" ({len(set(tests))} failing)" if tests else "")
    ctx.phase("gates", f"{label} · gates · {text}", attempt)
    return gate_run

"""`spool runs`: list a project's runs and show one with its attempts.

Read-only: the commands open ``state.db`` directly in SQLite's read-only mode, so they
work without the daemon and never run recovery or change anything.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import typer

from spoolhq.cli.common import fail, settings, table
from spoolhq.services.projects import ProjectError, run_data_dir
from spoolhq.services.runloop import (
    GatesReport,
    describe,
    describe_lock,
    describe_resolutions,
    describe_unverified,
    describe_withdrawn,
    gates_report,
    run_withdrawn,
    ticket_resolutions,
    unverified_items,
)
from spoolhq.services.runs import (
    ArtifactName,
    Attempt,
    EventKind,
    Run,
    RunKind,
    RunLog,
    RunLogError,
    Usage,
    attempt_files,
    mark_move,
    mark_resets,
    reset_text,
)

runs_app = typer.Typer(
    name="runs",
    help="Show a project's runs and their attempts (read-only).",
    no_args_is_help=True,
)

ProjectArg = Annotated[str, typer.Argument(help="Project name.")]

LIST_COLUMNS = ("ID", "TICKET", "STATUS", "STARTED", "ATTEMPTS", "TOKENS", "WEIGHTED")
ATTEMPT_COLUMNS = ("#", "KIND", "STATUS", "FAILURE", "INPUT", "OUTPUT", "COST", "FOLDER")
NONE = "-"
COVERAGE_MARKS = {"passed": "✓", "failed": "✗", "not_checked": "-"}


def _failure(attempt: Attempt) -> str:
    """The failure class (T71), ``(no_progress)`` if it stopped the ticket, and
    ``+repair`` when SpoolHQ ran the formatter on it: ``format+repair``; ``+lock`` when
    SpoolHQ locked its dependencies (T97). ``the agent never started`` when it didn't (T126)."""
    failure, text = attempt.failure, ""
    if failure:
        stop = failure.get("stop")
        text = str(failure["class"]) + (f"({stop})" if stop else "")
    if attempt.repair:
        text += "+repair"
    if (attempt.lock or {}).get("status") == "locked":
        text += "+lock"
    if attempt.never_started:
        text += (": " if text else "") + "the agent never started"
    return text or NONE


def _commands(attempt: Attempt) -> list[str]:
    """The agent's failed and genuinely denied commands (T98): a count line, then one line
    per command; nothing for an attempt from before T98."""
    if attempt.commands is None:
        return []
    failed, denied = attempt.commands.get("failed", []), attempt.commands.get("denied", [])
    stopped = attempt.commands.get("interrupted", [])  # T75; absent before it
    count = f"{len(failed)} failed · {len(denied)} denied"
    lines = [f"{attempt.number}  {count}" + (f" · {len(stopped)} interrupted" if stopped else "")]
    for entry in failed:
        code = entry.get("exit_code")
        lines.append(f"   failed{'' if code is None else f' (exit {code})'}: {entry['command']}")
    for entry in stopped:
        lines.append(f"   interrupted by a signal ({interrupted_text(entry)}): {entry['command']}")
    lines += [f"   denied: {command}" for command in denied]
    lines += [f"   warning: {text}" for text in attempt.commands.get("warnings", [])]
    return lines


def interrupted_text(entry: dict[str, Any]) -> str:
    """``exit 130, after 75 s``: a signal ended it; the time is SpoolHQ's clock (T75)."""
    seconds = entry.get("duration_s")
    return f"exit {entry['exit_code']}" + ("" if seconds is None else f", after {seconds:.0f} s")


def _gates(attempt: Attempt) -> GatesReport | None:
    """The attempt's gates; None when they didn't run, or for a damaged file, which hides its
    lines, not the run."""
    path = attempt_files(attempt.workspace, attempt).get(ArtifactName.GATES.value)
    if path is None:
        return None
    try:
        return gates_report(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def _bug_proof(attempt: Attempt) -> str | None:
    """What a bug's tests did on the code without the fix (T146): ``1  ✓ 1 test fails …``."""
    results = report.results if (report := _gates(attempt)) else []
    for gate in results:
        if gate.name == "bug_proof" and gate.state != "skipped":
            reason = gate.output.partition("\n")[0]
            return f"{attempt.number}  {COVERAGE_MARKS[gate.state]} {reason}"
    return None


def _coverage(attempt: Attempt) -> str | None:
    """The attempt's coverage check (T73): ``1  ✓ Coverage passed, 0.4 points to spare: …``;
    None when its gates didn't run or are from before T73."""
    check = report.coverage if (report := _gates(attempt)) else None
    if check is None:
        return None
    return f"{attempt.number}  {COVERAGE_MARKS[check.state]} {check.text}"


def _workspace(project: str) -> Path:
    projects_dir = settings().projects_dir
    try:
        workspace = run_data_dir(project, projects_dir)
    except ProjectError as exc:
        fail(f"error: {exc}")
    if not workspace.is_dir():
        fail(f"error: no project {project!r} in {projects_dir}")
    return workspace


@contextmanager
def _run_log(workspace: Path) -> Iterator[RunLog | None]:
    """The workspace's run log opened read-only, or None if it has no ``state.db`` yet."""
    try:
        run_log = RunLog.open_read_only(workspace)
    except FileNotFoundError:
        yield None
        return
    except (RunLogError, sqlite3.Error) as exc:
        fail(f"error: {exc}")
    with run_log:
        yield run_log


def _cost(micro_usd: int | None) -> str:
    if micro_usd is None:
        return NONE
    return f"${Decimal(micro_usd).scaleb(-6):f}"


def _tokens(usage: Usage) -> str:
    return (
        f"{usage.input_tokens} in · {usage.output_tokens} out · "
        f"{usage.cache_read_tokens} cache reads · {usage.weighted_tokens} weighted"
    )


def _policy(run: Run) -> str:
    """``pr · needs you: diff_size (812 lines > 400)``, ``direct · no rule holds``."""
    if run.policy is None:
        return NONE
    return f"{run.policy.get('mode')} · {describe(run.policy.get('rules', [])) or 'no rule holds'}"


@runs_app.command("list")
def list_command(
    project: ProjectArg,
    ticket: Annotated[str | None, typer.Option(help="Only this ticket's runs, like T04.")] = None,
    limit: Annotated[int, typer.Option(min=1, help="At most this many runs.")] = 50,
) -> None:
    """List runs, newest first, with their attempt count and total tokens."""
    workspace = _workspace(project)
    with _run_log(workspace) as run_log:
        rows: list[tuple[str, ...]] = []
        resets: list[str] = []
        if run_log is not None:
            try:
                runs = run_log.list_runs(ticket_id=ticket, limit=limit)
            except ValueError as exc:
                fail(f"error: {exc}")
            if ticket is None:
                resets = [reset_text(event) for event in mark_resets(run_log)]
            for run in runs:
                attempts = run_log.list_attempts(run.id)
                usage = run_log.run_usage(run.id)
                rows.append(
                    (
                        str(run.id),
                        run.ticket_id,
                        run.status.value,
                        run.started_at,
                        str(len(attempts)),
                        str(usage.total_tokens),
                        str(usage.weighted_tokens),
                    )
                )
    if not rows:
        typer.echo(f"No runs of {ticket} yet." if ticket else f"No runs in '{project}' yet.")
        return
    for line in table([LIST_COLUMNS, *rows]):
        typer.echo(line)
    if resets:
        typer.echo("\nCoverage mark resets:")
        for line in resets:
            typer.echo(f"  {line}")


@runs_app.command("show")
def show_command(
    project: ProjectArg,
    run_id: Annotated[int, typer.Argument(help="Run id, from `spool runs list`.")],
) -> None:
    """Show a run, then its attempts with their usage and folder."""
    workspace = _workspace(project)
    with _run_log(workspace) as run_log:
        if run_log is None:
            fail(f"error: run {run_id} not found")
        try:
            run = run_log.get_run(run_id)
        except KeyError as exc:
            fail(f"error: {exc.args[0]}")
        attempts = run_log.list_attempts(run_id)
        usage = run_log.run_usage(run_id)
        merges = [
            event.payload
            for event in run_log.events_since(0, run_id=run_id, limit=100_000)
            if event.kind is EventKind.INTEGRATE
        ]
        resets = [reset_text(event) for event in mark_resets(run_log) if event.run_id == run_id]
        is_ticket = run.kind is RunKind.TICKET
        resolved = ticket_resolutions(run_log, run.ticket_id) if is_ticket else []
        withdrawn = run_withdrawn(run_log, run_id)

    fields = {
        "id": str(run.id),
        "ticket": run.ticket_id,
        "status": run.status.value,
        "reason": run.reason or NONE,
        "started_at": run.started_at,
        "ended_at": run.ended_at or NONE,
        "policy": _policy(run),
        "tokens": _tokens(usage),
        "cost": _cost(usage.cost_micro_usd),
        "daemon": run.daemon_instance,
    }
    if moves := [move for payload in merges if (move := mark_move(payload))]:
        fields["coverage mark"] = moves[-1]
    if resets:
        fields["coverage reset"] = "; ".join(resets)
    width = max(len(key) for key in fields) + 1
    for key, value in fields.items():
        typer.echo(f"{key + ':':<{width}} {value}")

    unverified = describe_unverified(unverified_items(attempts))
    for section in (describe_resolutions(resolved), unverified, describe_withdrawn(withdrawn)):
        if section:
            typer.echo("")
        for line in section:
            typer.echo(line)

    typer.echo("")
    if not attempts:
        typer.echo("Attempts: none")
        return
    typer.echo(f"Attempts ({len(attempts)}):")
    rows = [
        (
            str(attempt.number),
            attempt.kind.value,
            attempt.status.value,
            _failure(attempt),
            str(attempt.input_tokens),
            str(attempt.output_tokens),
            _cost(attempt.cost_micro_usd),
            attempt.dir,
        )
        for attempt in attempts
    ]
    for line in table([ATTEMPT_COLUMNS, *rows]):
        typer.echo(f"  {line}")
    if locks := [a for a in attempts if a.lock]:
        typer.echo("\nDependencies:")
        for attempt in locks:
            typer.echo(f"  {attempt.number}  {describe_lock(attempt.lock or {})}")
    if commands := [line for attempt in attempts for line in _commands(attempt)]:
        typer.echo("\nAgent commands:")
        for line in commands:
            typer.echo(f"  {line}")
    if proofs := [proof for attempt in attempts if (proof := _bug_proof(attempt))]:
        typer.echo("\nBug proof:")
        for proof in proofs:
            typer.echo(f"  {proof}")
    if checks := [check for attempt in attempts if (check := _coverage(attempt))]:
        typer.echo("\nCoverage:")
        for check in checks:
            typer.echo(f"  {check}")

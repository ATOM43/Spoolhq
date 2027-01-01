"""Run a project's install, format, lint, test and smoke gates in a worktree, and check
"Done when" items."""

import os
import re
import socket
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path

from spoolhq.services.gates.cases import Case, ItemAssertions
from spoolhq.services.gates.command import (
    exact_command,
    gate_env,
    resolve_program,
    split_command,
)
from spoolhq.services.gates.datadir import data_dir_line, fresh_data_dir
from spoolhq.services.gates.detail import output_detail
from spoolhq.services.gates.model import (
    ACCEPTANCE,
    FORMAT,
    GATE_OK,
    SMOKE,
    AssertionCheck,
    DoneWhenCheck,
    GateCheck,
    GateName,
    GateResult,
    GateRun,
    GateStatus,
)
from spoolhq.services.gates.output import build_excerpt, clean, failing_tests
from spoolhq.services.gates.process import OUTPUT_CAP_BYTES, run_process, seconds_alive
from spoolhq.services.gates.sandbox import Sandbox
from spoolhq.services.gates.secrets import redact_file
from spoolhq.services.gates.ui_report import DuePage, UiReport, ask_for, read_report

# Seconds; project.yaml's gates.timeouts defaults.
DEFAULT_TIMEOUTS: dict[GateName, int] = {
    "install": 600,
    "lint": 300,
    "test": 900,
    "smoke": 300,
    "acceptance": 300,
}
START_HOLD_S = 5.0
"""How long a template's ``start`` command must keep running in the contract check."""
NOT_CHECKED_NOTE = "not checked: project.yaml declares no commands.smoke"
DISABLED_NOTE = "skipped: gates.smoke.enabled is false"
NO_FORMAT_NOTE = "skipped: project.yaml declares neither commands.format_check nor commands.format"
FORMAT_WRITES_NOTE = (
    "skipped: project.yaml declares commands.format but no commands.format_check, "
    "which is needed to check formatting without changing files"
)
GATE_ORDER: tuple[GateName, ...] = ("install", FORMAT, "lint", "test", SMOKE)
"""Format runs before lint: a failure's class is its first failing gate's."""
# "`just test` passes": a backticked command followed by the word "passes".
# A test run's output is only shown trimmed, so its log stays small.
TRY_CAP_BYTES = 1_000_000
_DONE_WHEN_RE = re.compile(r"`([^`]+)`\s+passes\b")


def run_gates(
    worktree: Path,
    commands: Mapping[str, str | None],
    timeouts: Mapping[str, float],
    log_dir: Path,
    *,
    sandbox: Sandbox,
    cap_bytes: int = OUTPUT_CAP_BYTES,
    on_gate: Callable[[GateName, tuple[GateResult, ...]], None] | None = None,
    log_root: Path | None = None,
    smoke_enabled: bool = True,
    status: Callable[[Path], Sequence[str]] | None = None,
    ui_pages: Sequence[DuePage] = (),
    cancel: threading.Event | None = None,
) -> GateRun:
    """Run install, format, lint, test and smoke in ``worktree``; each gate's output goes to
    ``<log_dir>/<gate>.log``. ``on_gate(name, done)`` is called before each gate that
    runs, with the results so far. An excerpt ends with its log's path, relative to
    ``log_root`` when given (the workspace).

    If install doesn't pass, lint and test are skipped. Lint and test both run even
    if lint fails, so one retry sees every error. A command that isn't set is skipped,
    except smoke: it is ``not_checked``, which doesn't fail the run but isn't a pass.
    A smoke command that times out fails, naming its limit. Format runs
    ``format_check``. With only ``format``, which rewrites files, it runs that only for a
    caller that passes ``status`` (its ``git status`` entries), as the run loop does: it
    fails if the worktree changed, and the change is left for the caller to commit. In
    every other case it is skipped, never passed. Smoke is asked to report on ``ui_pages``;
    what it said is the run's ``ui_report``. Setting ``cancel`` stops a command like a timeout.

    Each command runs in ``sandbox``; SandboxError when that can't start, never a result.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    env = gate_env(os.environ, platform=sys.platform)
    results: list[GateResult] = []
    report: UiReport | None = None
    for name in GATE_ORDER:
        command = commands.get(name) or ""
        install_failed = results and results[0].status not in GATE_OK
        if name == FORMAT:
            command = commands.get("format_check") or command
            if not command and not install_failed:
                results.append(_not_run(name, "", GateStatus.SKIPPED, NO_FORMAT_NOTE))
                continue
            if status is None and not commands.get("format_check") and not install_failed:
                results.append(_not_run(name, command, GateStatus.SKIPPED, FORMAT_WRITES_NOTE))
                continue
        if name == SMOKE and not command:
            results.append(_not_run(name, "", GateStatus.NOT_CHECKED, NOT_CHECKED_NOTE))
            continue
        if not command or install_failed:
            results.append(_not_run(name, command, GateStatus.SKIPPED, ""))
            continue
        if name == SMOKE and not smoke_enabled:
            results.append(_not_run(name, command, GateStatus.SKIPPED, DISABLED_NOTE))
            continue
        if on_gate is not None:
            on_gate(name, tuple(results))
        log_path = log_dir / f"{name}.log"
        run = partial(
            _run_gate,
            name,
            command,
            worktree=worktree,
            env=env,
            sandbox=sandbox,
            timeout_s=timeouts.get(name) or timeouts["lint"],  # format: lint's limit
            log_path=log_path,
            cap_bytes=cap_bytes,
            cancel=cancel,
            log_label=(log_path.relative_to(log_root) if log_root else log_path).as_posix(),
        )
        if name == FORMAT:
            result = _format_gate(run, command, commands, partial(_status, status, worktree))
        elif name == SMOKE:
            result, report = _smoke_gate(run, env, log_path, ui_pages)
        else:
            result = run()
        if name == SMOKE and result.status is GateStatus.TIMED_OUT:
            limit = f"gate 'smoke': `{command}` timed out after its {timeouts[name]:g} s limit"
            result = replace(result, status=GateStatus.FAILED, excerpt=f"{limit}\n{result.excerpt}")
        results.append(result)
    return GateRun(tuple(results), report)


def _format_gate(
    run: Callable[[], GateResult],
    command: str,
    commands: Mapping[str, str | None],
    status: Callable[[], Sequence[str] | None],
) -> GateResult:
    """Run the format command, matched token for token against the declared ones. A
    check command decides by its exit code; ``format`` itself by whether git sees the
    worktree change."""
    refused = exact_command(command, commands)
    if isinstance(refused, str):
        return _not_run(FORMAT, command, GateStatus.ERROR, f"gate 'format': {refused}")
    if commands.get("format_check"):
        return run()
    # shortcut: compares status entries, so reformatting a file that was already modified
    # goes unseen; the run loop commits first, so upgrade only if another caller needs it.
    before = status()
    result = run()
    if result.status is not GateStatus.PASSED:
        return result
    after = status()
    if before is None or after is None:
        message = "gate 'format': git status failed, so a change by `format` can't be seen"
        return replace(result, status=GateStatus.ERROR, excerpt=message)
    if after == before:
        return result
    changed = sorted(set(after) - set(before))
    excerpt = f"`{command}` changed {len(changed)} files: {', '.join(changed[:20])}"
    return replace(result, status=GateStatus.FAILED, excerpt=excerpt)


def _smoke_gate(
    run: Callable[..., GateResult],
    env: Mapping[str, str],
    log_path: Path,
    ui_pages: Sequence[DuePage],
) -> tuple[GateResult, UiReport | None]:
    """Smoke starts the app: it gets its own new, empty ``SPOOLHQ_DATA_DIR``, removed after,
    named at the end of its log and, when it doesn't pass, at the start of its excerpt.
    With ``ui_pages``, a passed one's page report is read before that."""
    with fresh_data_dir(env) as (data_env, data):
        result = run(env=ask_for(ui_pages, data_env, data))
        passed = result.status is GateStatus.PASSED
        report = read_report(ui_pages, data) if ui_pages and passed else None
    where = data_dir_line(data)
    if log_path.exists():
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"{where}\n")
    if passed:
        return result, report
    return replace(result, excerpt=f"{where}\n{result.excerpt}"), None


def _status(status: Callable[[Path], Sequence[str]] | None, worktree: Path) -> Sequence[str] | None:
    if status is None:  # only with format_check, which never asks
        return None
    try:
        return status(worktree)
    except Exception:  # noqa: BLE001 - the caller's git error; this package imports no git
        return None


def try_command(
    name: GateName,
    command: str,
    cwd: Path,
    timeout_s: float,
    cancel: threading.Event | None = None,
    *,
    sandbox: Sandbox,
) -> GateResult:
    """Run one command as its gate would, once (the app's **Test** button).

    Setting ``cancel`` stops it like a timeout. The log goes to a temp folder that is
    removed afterwards, so ``log_path`` is ``None``; ``excerpt`` is the trimmed output
    whether or not the command passed.
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        log_path = Path(folder) / f"{name}.log"
        result = _run_gate(
            name,
            command,
            worktree=cwd,
            env=gate_env(os.environ, platform=sys.platform),
            sandbox=sandbox,
            timeout_s=timeout_s,
            log_path=log_path,
            cap_bytes=TRY_CAP_BYTES,
            cancel=cancel,
        )
        if result.status is GateStatus.PASSED:
            output = clean(log_path.read_bytes().decode("utf-8", errors="replace"))
            result = replace(result, excerpt=build_excerpt(output))
    return replace(result, log_path=None)


def check_start(
    command: str, cwd: Path, hold_s: float = START_HOLD_S, *, sandbox: Sandbox
) -> str | None:
    """Start a long-running command (a template's ``start``) with a free port as its last
    argument and a new, empty ``SPOOLHQ_DATA_DIR``, and stop its process group after
    ``hold_s``. Returns why it fails the check, or ``None`` if it kept running."""
    env = gate_env(os.environ, platform=sys.platform)
    try:
        argv = split_command(command)
    except ValueError as exc:
        return str(exc)
    program = resolve_program(argv[0], env, cwd)
    if program is None:
        return f"program '{argv[0]}' not found on PATH"
    try:
        port = free_port()
        started = [program, *argv[1:], str(port)]
        with (
            fresh_data_dir(env) as (data_env, _),
            sandbox.wrap(started, cwd=cwd, env=data_env, network=True) as (wrapped, inside),
        ):
            exited_after = seconds_alive(wrapped, cwd=cwd, env=inside, hold_s=hold_s)
    except OSError as exc:
        return f"couldn't start '{argv[0]}': {exc.strerror or exc}"
    if exited_after is None:
        return None
    if not free_port(port):
        # Another program took the port in between: not the template's fault.
        return f"couldn't be checked: port {port} was taken by another program; try again"
    return f"exited after {exited_after:.1f}s; it must keep running"


def free_port(port: int = 0) -> int:
    """Bind ``127.0.0.1:port`` (0: any free port) and release it; returns the port, or 0 if
    it is in use."""
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return 0
        bound: int = sock.getsockname()[1]
    return bound


def _not_run(name: GateName, command: str, status: GateStatus, message: str) -> GateResult:
    return GateResult(name, command, status, None, 0.0, message, (), 0, False, None)


def _run_gate(
    name: GateName,
    command: str,
    *,
    worktree: Path,
    env: Mapping[str, str],
    sandbox: Sandbox,
    timeout_s: float,
    log_path: Path,
    cap_bytes: int,
    cancel: threading.Event | None = None,
    log_label: str = "",
) -> GateResult:
    try:
        argv = split_command(command)
    except ValueError as exc:
        return _not_run(name, command, GateStatus.ERROR, f"gate '{name}': {exc}")
    program = resolve_program(argv[0], env, worktree)
    if program is None:
        message = f"gate '{name}': program '{argv[0]}' not found on PATH"
        return _not_run(name, command, GateStatus.ERROR, message)

    start = time.monotonic()
    network = sandbox.allows_network(name)
    try:
        with sandbox.wrap([program, *argv[1:]], cwd=worktree, env=env, network=network) as (
            wrapped,
            inside,
        ):
            result = run_process(
                wrapped,
                cwd=worktree,
                env=inside,
                timeout_s=timeout_s,
                log_path=log_path,
                cap_bytes=cap_bytes,
                cancel=cancel,
            )
    except OSError as exc:
        message = f"gate '{name}': couldn't start '{argv[0]}': {exc.strerror or exc}"
        return _not_run(name, command, GateStatus.ERROR, message)
    duration = time.monotonic() - start
    redact_file(log_path)  # the log is stored and shown; the excerpt is read from it

    if result.timed_out:
        status = GateStatus.TIMED_OUT
    elif result.exit_code == 0:
        status = GateStatus.PASSED
    else:
        status = GateStatus.FAILED
    excerpt = ""
    detail = ""
    trimmed = False
    tests: tuple[str, ...] = ()
    if status is not GateStatus.PASSED:
        # The log is at most the cap (20 MB) plus the cut line.
        output = clean(log_path.read_bytes().decode("utf-8", errors="replace"))
        excerpt, tests = build_excerpt(output, log=log_label), failing_tests(output)
        detail = output_detail(tests, output)
        trimmed = not excerpt.startswith(output)
    return GateResult(
        name=name,
        command=command,
        status=status,
        exit_code=result.exit_code,
        duration_s=duration,
        excerpt=excerpt,
        failing_tests=tests,
        output_lines=result.output_lines,
        output_truncated=result.output_truncated,
        log_path=log_path,
        excerpt_trimmed=trimmed,
        detail=detail,
    )


def _gate_of(command: str, commands: Mapping[str, str | None]) -> str | None:
    """The gate that runs exactly ``command``, or ``None``."""
    name = next((name for name, configured in commands.items() if configured == command), None)
    return FORMAT if name == "format_check" else name


def check_done_when(
    done_when_lines: Iterable[str], commands: Mapping[str, str | None], run: GateRun
) -> tuple[DoneWhenCheck, ...]:
    """Map items like `` `just test` passes `` to that gate's result.

    Only a backticked command equal to a configured one counts; any other is reported
    as ``not_a_gate`` and never run, because ticket text is untrusted. Items without a
    backticked command followed by "passes" are left out.
    """
    statuses: dict[str, GateStatus] = {result.name: result.status for result in run.results}
    checks: list[DoneWhenCheck] = []
    for item in done_when_lines:
        match = _DONE_WHEN_RE.search(item)
        if match is None:
            continue
        command = re.sub(r"\s*\n\s*", " ", match[1])  # Markdown reads a wrapped span as one line
        name = _gate_of(command, commands)
        if name is None:
            checks.append(DoneWhenCheck(item, command, "not_a_gate"))
        else:
            passed = statuses.get(name) is GateStatus.PASSED
            checks.append(DoneWhenCheck(item, command, "passed" if passed else "failed"))
    return tuple(checks)


GATE_CHECK = "gate:"
"""The prefix of a "Done when" item's ``check`` that names the gate proving it."""


def gate_checked(
    items: Sequence[tuple[str, str | None]],
    commands: Mapping[str, str | None],
    run: GateRun,
    declined: Collection[int] = (),
    cases: Sequence[Case] = (),
    assertions: Sequence[ItemAssertions] = (),
    resolved: Collection[int] = (),
) -> dict[int, GateCheck]:
    """Item number (from 1) → how the gates checked it, for each ``(text, check)`` item the
    gates have a say in. An item that only says a configured command passes takes that
    command's result (``check_done_when``). For any other, what is proved is one union: the
    ``asserts`` of its ``cases`` when acceptance passed, and the ``gate_asserts`` of every
    other gate that passed. When that covers all its ``assertions`` the gates checked it;
    otherwise its check is ``partial`` and the reviewer judges it. A command the item names
    or a ``gate:<name>`` check proves nothing by itself, only gets its result named; one
    that didn't pass is never a pass.

    Gate names are only looked up among ``run``'s results; nothing in an item is ever run.
    A ``declined`` item (no acceptance case could check it) that names no command is left
    to the reviewer, and so is one marked ``gate:acceptance`` that no case checks. A
    ``resolved`` item (the block resolver changed it or its cases, T95) is always the
    reviewer's, whatever any gate proves."""
    passed: set[str] = {r.name for r in run.results if r.status is GateStatus.PASSED}
    proving: dict[int, list[Case]] = {}
    for case in cases:
        proving.setdefault(case.item, []).append(case)
    claims = {entry.item: entry for entry in assertions}
    checked: dict[int, GateCheck] = {}
    for number, (text, check) in enumerate(items, start=1):
        if number in resolved:
            continue
        gates: dict[str, str] = {}  # each other gate that passed → how to name it
        named = next(iter(check_done_when([text], commands, run)), None)
        if named and (gate := _gate_of(named.command, commands)):
            label = f"`{named.command}`"
            if named.status != "passed" or _DONE_WHEN_RE.fullmatch(text.strip()):
                checked[number] = GateCheck(named.status == "passed", label)
                continue
            gates[gate] = label
        elif number in declined:
            continue
        entry = claims.get(number)
        marked = check.removeprefix(GATE_CHECK) if check and check.startswith(GATE_CHECK) else None
        for gate in (marked, *(entry.gate_asserts if entry else ())):
            if gate in passed and gate != ACCEPTANCE:
                gates.setdefault(gate, gate)
        shown = proving.get(number, [])
        if (ACCEPTANCE in passed and shown) or gates:
            checked[number] = _coverage(shown if ACCEPTANCE in passed else [], gates, entry)
        elif marked and marked not in passed:
            names = tuple(case.name for case in shown) if marked == ACCEPTANCE else ()
            checked[number] = GateCheck(False, marked, names)
    return checked


def _coverage(
    cases: Sequence[Case], gates: Mapping[str, str], entry: ItemAssertions | None
) -> GateCheck:
    """What an item's passed ``cases`` and ``gates`` (name → label) prove of its assertions,
    by counting indexes: no text is read. Without assertions nothing says they cover it."""
    claims = entry.assertions if entry else []
    declared = entry.gate_asserts if entry else {}
    found = tuple(
        AssertionCheck(
            text,
            tuple(case.name for case in cases if index in (case.asserts or ())),
            tuple(label for gate, label in gates.items() if index in declared.get(gate, ())),
        )
        for index, text in enumerate(claims, start=1)
    )
    said: list[str] = [*([ACCEPTANCE] if cases else []), *gates.values()]
    check = GateCheck(True, said[0], tuple(case.name for case in cases), also=tuple(said[1:]))
    if found and all(claim.cases or claim.gates for claim in found):
        return check
    return replace(check, partial=True, assertions=found)

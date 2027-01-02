"""The acceptance gate: run a ticket's cases (``cases.py``) in its worktree.

Command cases run without a shell, each argument list checked against the commands the
implementer may run, or matched token for token to one the ticket declares. For HTTP
cases the runner binds a free ephemeral port, starts the app with the ``start`` command
and that port as its last argument, waits a bounded time for it to accept connections,
runs the cases against ``http://127.0.0.1:<port>``, and stops everything it started
(``ProcessTree``) whether the cases pass, fail or time out. It then checks nothing
listens on the port: a server left holding it fails the gate. No case sees what another
did (T177): each command case and each start of the app gets its own new, empty
``SPOOLHQ_DATA_DIR`` (``datadir.py``), and only cases that read share a started app
(``_sharing``). See ``docs/gates.md#acceptance``.
"""

import socket
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO, Any

import httpx

from spoolhq.services.gates.cases import (
    BeforeStep,
    Case,
    CommandCase,
    HttpCase,
    HttpStep,
)
from spoolhq.services.gates.command import command_refusal, resolve_program, split_command
from spoolhq.services.gates.datadir import (
    OWN_DATA_DIRS,
    fresh_data_dir,
    ignored_reason,
    is_empty,
)
from spoolhq.services.gates.matching import OUTPUT_CHARS, fill, select_value, subset_mismatch
from spoolhq.services.gates.model import ACCEPTANCE, GateResult, GateStatus
from spoolhq.services.gates.output import clean
from spoolhq.services.gates.runner import free_port
from spoolhq.services.gates.sandbox import Sandbox
from spoolhq.services.gates.secrets import redact_file
from spoolhq.services.gates.tree import ProcessTree

READY_WAIT_S = 60.0
"""At most this long for the app to accept connections, within the gate's timeout."""
POLL_S = 0.1
REQUEST_TIMEOUT_S = 30.0
PORT_FREE_WAIT_S = 5.0
WRITES = ("POST", "PUT", "PATCH", "DELETE")
"""Methods whose success should leave state in ``SPOOLHQ_DATA_DIR`` (GET, HEAD, OPTIONS don't)."""
OUT_OF_TIME = "not run: the gate's time limit ran out"


@dataclass
class _Starts:
    """How often the app was started, and the seconds until it answered or was given up."""

    count: int = 0
    seconds: float = 0.0


def acceptance_summary(cased: int, declined: int, withdrawn: int = 0) -> str:
    """The gate's command when items were declined or cases withdrawn: never a pass."""
    items = f"{cased} item{'' if cased == 1 else 's'}"
    line = f"acceptance cases: {items} with cases, {declined} declined and left to the reviewer"
    cases = f"{withdrawn} case{'' if withdrawn == 1 else 's'}"
    return f"{line}, {cases} withdrawn" if withdrawn else line


def run_acceptance(
    worktree: Path,
    cases: Sequence[Case],
    *,
    start: str | None,
    allowed: Sequence[str],
    exact: Sequence[Sequence[str]] = (),
    env: Mapping[str, str],
    sandbox: Sandbox,
    timeout_s: float,
    log_path: Path,
    not_checked: str,
    withdrawn: Sequence[str] = (),
) -> GateResult:
    """Run ``cases``; with none, ``not_checked`` (the reason) and never a pass. Each case
    gets one line in ``log_path``; the excerpt lists the failing ones, then
    ``not_checked``, the items no case covers, and ``withdrawn``, one line per case that was
    left out, whatever the outcome: a partly checked ticket says so in the gate's command
    and excerpt.

    Each command case and each start of the app has a new, empty ``SPOOLHQ_DATA_DIR``,
    removed afterwards however the gate ends. If a ``before`` step's non-GET request
    succeeded and that case's directory is still empty once its app is stopped, the app
    keeps its state elsewhere and results aren't repeatable: the gate is ``not_checked``,
    never passed, whatever the cases said."""
    began = time.monotonic()
    if not cases:
        note = "\n".join([*not_checked.splitlines(), *withdrawn])
        return _result(GateStatus.NOT_CHECKED, note, began, None, 0)
    deadline = began + timeout_s
    log_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    failed = timed_out = False
    ignored: str | None = None
    for case in (c for c in cases if c.command is not None):
        assert case.command is not None  # noqa: S101 - filtered just above
        with fresh_data_dir(env) as (own, _):
            problem = _run_command(case.command, worktree, own, sandbox, (allowed, exact), deadline)
        failed |= problem is not None
        timed_out |= time.monotonic() >= deadline
        lines.append(_line(case, problem))
    http = [case for case in cases if case.http is not None]
    starts = _Starts()
    if http:
        server_log = log_path.with_name(f"{log_path.stem}-start.log")
        problems, server, ignored = _run_http(
            http, worktree, env, sandbox, start, deadline, server_log, starts
        )
        failed |= server is not None or any(p is not None for p in problems)
        lines += [_line(case, problem) for case, problem in zip(http, problems, strict=True)]
        lines += [f"✗ {server}"] if server else []
        timed_out |= time.monotonic() >= deadline
    logged = [OWN_DATA_DIRS, *lines, *([ignored] if ignored else [])]
    log_path.write_text("\n".join(logged) + "\n", encoding="utf-8")
    redact_file(log_path)
    if timed_out and failed:
        limit = f"gate 'acceptance' timed out after its {timeout_s:g} s limit"
        times = f"{starts.count} time{'' if starts.count == 1 else 's'}"
        took = f"; the app was started {times}, which took {starts.seconds:.1f} s"
        lines.insert(0, limit + (took if http else ""))
    status = GateStatus.FAILED if failed else GateStatus.PASSED
    shown = [line for line in lines if not line.startswith("✓")] if failed else []
    shown += [OWN_DATA_DIRS] if failed else []
    if ignored is not None:
        status, shown = GateStatus.NOT_CHECKED, [ignored, OWN_DATA_DIRS]
    shown += [*not_checked.splitlines(), *withdrawn]
    left = len(not_checked.splitlines())
    command = acceptance_summary(len({case.item for case in cases}), left, len(withdrawn))
    result = _result(status, "\n".join(shown), began, log_path, len(lines))
    return replace(result, command=command) if left or withdrawn else result


def _result(
    status: GateStatus, excerpt: str, began: float, log: Path | None, lines: int
) -> GateResult:
    return GateResult(
        name=ACCEPTANCE,
        command="acceptance cases",
        status=status,
        exit_code=None,
        duration_s=time.monotonic() - began,
        excerpt=excerpt,
        failing_tests=(),
        output_lines=lines,
        output_truncated=False,
        log_path=log,
    )


def _line(case: Case, problem: str | None) -> str:
    mark = "✓" if problem is None else "✗"
    return f"{mark} {case.name} (Done when item {case.item})" + (f": {problem}" if problem else "")


def _quote(text: str) -> str:
    text = clean(text).strip()
    return repr(text if len(text) <= OUTPUT_CHARS else text[:OUTPUT_CHARS] + "…")


def _run_command(
    case: CommandCase,
    worktree: Path,
    env: Mapping[str, str],
    sandbox: Sandbox,
    allowed: tuple[Sequence[str], Sequence[Sequence[str]]],
    deadline: float,
) -> str | None:
    if refused := command_refusal(case.argv, *allowed):
        return refused
    program = resolve_program(case.argv[0], env, worktree)
    if program is None:
        return f"program '{case.argv[0]}' not found on PATH"
    with sandbox.wrap([program, *case.argv[1:]], cwd=worktree, env=env, network=False) as (
        argv,
        inside,
    ):
        return _judge_command(case, argv, worktree, inside, deadline)


def _judge_command(
    case: CommandCase, argv: list[str], worktree: Path, env: Mapping[str, str], deadline: float
) -> str | None:
    try:
        tree = ProcessTree(
            argv,
            cwd=worktree,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        return f"couldn't start '{case.argv[0]}': {exc.strerror or exc}"
    try:
        out, _ = tree.proc.communicate(timeout=max(deadline - time.monotonic(), 0))
    except subprocess.TimeoutExpired:
        tree.stop()
        tree.proc.communicate()
        return "timed out"
    except BaseException:  # a cancel
        tree.stop()
        raise
    tree.stop()  # anything it left running
    stdout = out.decode("utf-8", errors="replace")
    if tree.proc.returncode != case.exit_code:
        code = tree.proc.returncode
        return f"exit code {code}, expected {case.exit_code}; stdout {_quote(stdout)}"
    if case.stdout not in stdout:
        return f"stdout doesn't contain {case.stdout!r}; got {_quote(stdout)}"
    return None


def _answers(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=POLL_S):
            return True
    except OSError:
        return False


def _port_released(port: int) -> bool:
    """Nothing listens on ``port`` any more. Not a bind test: the closed connections leave
    it in TIME_WAIT, which refuses a bind without any process holding it."""
    end = time.monotonic() + PORT_FREE_WAIT_S
    while _answers(port):
        if time.monotonic() >= end:
            return False
        time.sleep(POLL_S)
    return True


def _sharing(cases: Sequence[Case]) -> list[list[Case]]:
    """``cases``, in order, split by the started app they run against: one app takes cases
    until one of them sends anything but a read, whatever that is answered."""
    groups: list[list[Case]] = []
    used = True
    for case in cases:
        assert case.http is not None  # noqa: S101 - only HTTP cases come here
        if used:
            groups.append([])
        groups[-1].append(case)
        used = any(step.method in WRITES for step in (*case.http.before, case.http))
    return groups


def _run_http(
    cases: Sequence[Case],
    worktree: Path,
    env: Mapping[str, str],
    sandbox: Sandbox,
    start: str | None,
    deadline: float,
    server_log: Path,
    starts: _Starts,
) -> tuple[list[str | None], str | None, str | None]:
    """One problem (or ``None``) per case, any problem with a server that ran its cases, and
    why the results aren't repeatable, if so. Once the app can't start or be stopped, or the
    time is up, it isn't started again and the cases left are marked as not run."""
    problems: list[str | None] = []
    not_run = server = ignored = None
    # Unbuffered: the apps write to the same open file, so each line must land in its place.
    with server_log.open("wb", buffering=0) as output:
        for group in _sharing(cases):
            if not_run is None and time.monotonic() >= deadline:
                not_run = OUT_OF_TIME
            if not_run is not None:
                problems += [not_run] * len(group)
                continue
            writes: list[str] = []  # the before steps' successful non-GET requests
            with fresh_data_dir(env) as (own, data):
                found, broken = _serve_and_request(
                    group, worktree, own, sandbox, start, deadline, output, writes, starts
                )
                if writes and is_empty(data):
                    ignored = ignored or ignored_reason(writes[0], data)
            if broken is not None:
                not_run = f"not run: {broken}"
                server = broken if found else None
            problems += found or [not_run] * len(group)
    redact_file(server_log)
    return problems, server, ignored


def _serve_and_request(
    cases: Sequence[Case],
    worktree: Path,
    env: Mapping[str, str],
    sandbox: Sandbox,
    start: str | None,
    deadline: float,
    output: IO[bytes],
    writes: list[str],
    starts: _Starts,
) -> tuple[list[str | None], str | None]:
    """One problem (or ``None``) per case, none when the app never answered, and any problem
    with the server itself. ``writes`` gets each ``before`` step's successful non-GET request."""
    if not start:
        return [], "no `start` command: declare commands.start or gates.acceptance.start"
    try:
        argv = split_command(start)
    except ValueError as exc:
        return [], f"start command: {exc}"
    program = resolve_program(argv[0], env, worktree)
    if program is None:
        return [], f"start command: program '{argv[0]}' not found on PATH"
    port = free_port()
    first = " ".join(clean(cases[0].name).split())
    # The app before it may have ended in the middle of a line.
    before = "\n" if starts.count else ""
    output.write(f"{before}--- app started for case: {first}\n".encode(errors="replace"))
    # The host's network: the requests below come from outside the sandbox.
    with sandbox.wrap([program, *argv[1:], str(port)], cwd=worktree, env=env, network=True) as (
        wrapped,
        inside,
    ):
        try:
            tree = ProcessTree(
                wrapped, cwd=worktree, env=inside, stdout=output, stderr=subprocess.STDOUT
            )
        except OSError as exc:
            return [], f"couldn't start '{argv[0]}': {exc.strerror or exc}"
        return _request_all(cases, tree, port, f"`{start} {port}`", deadline, writes, starts)


def _not_ready(tree: ProcessTree, port: int, shown: str, ready_by: float) -> str | None:
    """Wait for the app to accept connections; why it doesn't, or ``None``."""
    while not _answers(port):
        # Exit 0 may be a launcher whose server is still coming up: keep waiting for it.
        if tree.proc.poll() not in (None, 0):
            return f"{shown} exited with code {tree.proc.returncode} before answering"
        if time.monotonic() >= ready_by:
            return f"{shown} didn't accept connections on port {port} in time"
        time.sleep(POLL_S)
    return None


def _request_all(
    cases: Sequence[Case],
    tree: ProcessTree,
    port: int,
    shown: str,
    deadline: float,
    writes: list[str],
    starts: _Starts,
) -> tuple[list[str | None], str | None]:
    """Wait for the app, run the cases against it, and stop it however that ends."""
    problems: list[str | None] = []
    server: str | None = None
    try:
        began = time.monotonic()
        problem = _not_ready(tree, port, shown, min(deadline, began + READY_WAIT_S))
        starts.count, starts.seconds = starts.count + 1, starts.seconds + time.monotonic() - began
        if problem is not None:
            return [], problem
        base = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base, trust_env=False, follow_redirects=False) as client:
            for case in cases:
                assert case.http is not None  # noqa: S101 - only HTTP cases come here
                left = deadline - time.monotonic()
                found = OUT_OF_TIME if left <= 0 else _request(client, case.http, left, writes)
                problems.append(found)
    finally:
        tree.stop()
        if not _port_released(port):
            server = f"port {port} was still held after the app was stopped"
    return problems, server


def _request(client: httpx.Client, case: HttpCase, left: float, writes: list[str]) -> str | None:
    """Run ``case``'s steps in order; the expectations apply to the last one. A ``before``
    step's non-GET request that succeeds is added to ``writes``."""
    ids: dict[int, Any] = {}
    bound: dict[str, Any] = {}
    end = time.monotonic() + left
    steps: list[HttpStep] = [*case.before, case]
    for number, step in enumerate(steps, 1):
        last = number == len(steps)
        shown = f"{step.method} {step.path}" + ("" if len(steps) == 1 else f" (step {number})")
        try:
            path = fill(step.path, ids, in_path=True, bound=bound)
            body = fill(step.body, ids, bound=bound)
        except KeyError as exc:
            return f"{shown}: step {exc.args[0]}'s response had no id"
        remaining = end - time.monotonic()
        if remaining <= 0:
            return f"{shown}: timed out"
        try:
            response = client.request(
                step.method, path, json=body, timeout=min(remaining, REQUEST_TIMEOUT_S)
            )
        except httpx.HTTPError as exc:
            return f"{shown}: request failed: {exc}"
        if last:
            return _expect(case, response, shown, ids)
        if response.status_code >= 400:
            return f"{shown}: status {response.status_code}, so the steps after it can't run"
        if step.method in WRITES and response.is_success:
            writes.append(f"{step.method} {step.path}")
        try:
            found = response.json()
        except ValueError:
            found = None
        if isinstance(found, dict) and "id" in found:
            ids[number] = found["id"]
        if isinstance(step, BeforeStep) and step.select is not None:
            value, why = select_value(step.select, found)
            if why is not None:
                return f"{shown}: {why}"
            bound[step.select.as_] = value
    return None  # pragma: no cover - the last step always returns


def _expect(
    case: HttpCase, response: httpx.Response, shown: str, ids: dict[int, Any]
) -> str | None:
    if response.status_code != case.status:
        return f"{shown}: status {response.status_code}, expected {case.status}"
    if case.json_subset is None:
        return None
    try:
        body = response.json()
    except ValueError:
        return f"{shown}: the response isn't JSON: {_quote(response.text)}"
    try:
        expected = fill(case.json_subset, ids)
    except KeyError as exc:
        return f"{shown}: step {exc.args[0]}'s response had no id"
    found = subset_mismatch(expected, body)
    return f"{shown}: {found}" if found else None

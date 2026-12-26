"""Run loop fixtures: a project with tickets, generated agent transcripts, fake gates."""

import json
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import (
    AgentPolicy,
    AgentRunner,
    BackendInfo,
    Budget,
    FakeRunner,
    RunResult,
)
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.gates import DuePage, GateName, GateResult, GateRun, GateStatus, Sandbox
from spoolhq.services.projects import init_project, load_project, save_project
from spoolhq.services.runloop import (
    Agents,
    IntegrationResult,
    IntegrationStatus,
    Integrator,
    RunContext,
    RunLoop,
)
from spoolhq.services.runs import RunRegistry
from spoolhq.services.scheduler import apply_transition
from tests.conftest import commit_file, fake_tool_cmd, run_git

RESET_EPOCH = 1792317600  # 2026-10-18T10:00:00Z
RESET_AT = datetime.fromtimestamp(RESET_EPOCH, UTC)

INIT_TOOLS = ["Bash", "Edit", "Glob", "Grep", "Read", "Write"]
REVIEW_TOOLS = ["Glob", "Grep", "Read"]


# --- transcripts -----------------------------------------------------------------------


def _init(tools: list[str]) -> dict[str, Any]:
    return {
        "type": "system",
        "subtype": "init",
        "tools": tools,
        "mcp_servers": [],
        "model": "claude-test-model",
        "permissionMode": "dontAsk",
        "claude_code_version": "2.1.302",
    }


def _assistant(
    content: list[dict[str, Any]], tokens: int, msg_id: str, cache_reads: int = 0
) -> dict[str, Any]:
    usage = {
        "input_tokens": tokens,
        "output_tokens": tokens // 4,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": cache_reads,
    }
    message = {
        "id": msg_id,
        "role": "assistant",
        "model": "claude-test-model",
        "content": content,
        "usage": usage,
    }
    return {"type": "assistant", "message": message}


def _result(
    text: str, tokens: int, subtype: str = "success", cache_reads: int = 0, **extra: Any
) -> dict[str, Any]:
    return {
        "type": "result",
        "subtype": subtype,
        "is_error": subtype != "success",
        "duration_ms": 1000,
        "duration_api_ms": 900,
        "num_turns": 2,
        "session_id": "fake",
        "usage": {
            "input_tokens": tokens,
            "output_tokens": tokens // 4,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": cache_reads,
        },
        "permission_denials": [],
        "result": text,
        **extra,
    }


# A provider overload as Claude Code 2.1.353 ends the run on it (T91).
OVERLOADED = _result(
    "API Error: Repeated 529 Overloaded errors",
    0,
    is_error=True,
    api_error_status=529,
    api_error_type="overloaded_error",
    terminal_reason="api_error",
)


class Transcripts:
    """Writes stream-json transcripts for ``FakeRunner`` into a temp folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir()
        self.count = 0

    def _write(self, lines: list[dict[str, Any]]) -> Path:
        self.count += 1
        path = self.folder / f"t{self.count:03d}.jsonl"
        path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        return path

    def implement(
        self,
        files: Mapping[str, str] | None = None,
        *,
        note: str = "Added hello.",
        summary: str | None = "Hello added.",
        decisions: Sequence[Mapping[str, str]] = (),
        final: str | None = None,
        tokens: int = 1000,
        cache_reads: int = 0,
        outcome: str = "success",
    ) -> Path:
        """An implementer run writing ``files``; ``outcome``: success, usage_limit,
        overloaded, error, policy_violation or max_turns. The final message ends with a run note of
        ``note``, ``summary`` (left out if None) and ``decisions``, unless ``final``
        replaces the whole message."""
        if outcome == "policy_violation":
            return self._write([{**_init([*INIT_TOOLS, "WebFetch"])}])
        writes = [
            {
                "type": "tool_use",
                "id": f"w{i}",
                "name": "Write",
                "input": {"file_path": p, "content": c},
            }
            for i, (p, c) in enumerate((files or {"hello.py": "x = 1\n"}).items())
        ]
        lines = [_init(INIT_TOOLS), _assistant(writes, tokens, "m1", cache_reads)]
        if outcome == "usage_limit":
            info = {"status": "rejected", "resetsAt": RESET_EPOCH, "rateLimitType": "five_hour"}
            lines.append({"type": "rate_limit_event", "rate_limit_info": info})
            lines.append(_result(f"Claude AI usage limit reached|{RESET_EPOCH}", 0, is_error=True))
        elif outcome == "overloaded":
            lines.append(OVERLOADED)
        elif outcome == "error":
            lines.append(_result("", 0, "error_during_execution", errors=["API Error: 500"]))
        elif outcome == "max_turns":
            lines.append(_result("", tokens, "error_max_turns"))
        else:
            fields = {"progress": note, "summary": summary, "decisions": list(decisions)}
            body = json.dumps({k: v for k, v in fields.items() if v is not None})
            text = f"Done.\n<run-note>{body}</run-note>" if final is None else final
            lines.append(_result(text, tokens, cache_reads=cache_reads))
        return self._write(lines)

    def review(
        self,
        kind: str,
        met: Sequence[bool | None] = (True, True, True),
        reasons: Sequence[str] | None = None,
        *,
        tokens: int = 500,
        outcome: str = "success",
        file: str = "hello.py",
        scope: Mapping[str, str] | None = None,
        product: Sequence[Mapping[str, Any]] | None = None,
    ) -> Path:
        """A reviewer run ending with a ``<review>`` block, its evidence in ``file``.
        ``met`` (``None``: not checked), the ``scope`` findings and the ``product`` problems (left
        out of the answer if None) decide the verdict;
        ``kind`` only says which is meant, but ``unreadable`` ends without a block."""
        if outcome == "overloaded":
            return self._write([_init(REVIEW_TOOLS), OVERLOADED])
        if outcome == "usage_limit":
            info = {"status": "rejected", "resetsAt": RESET_EPOCH, "rateLimitType": "five_hour"}
            return self._write(
                [
                    _init(REVIEW_TOOLS),
                    {"type": "rate_limit_event", "rate_limit_info": info},
                    _result(f"Claude AI usage limit reached|{RESET_EPOCH}", 0, is_error=True),
                ]
            )
        items = [
            {
                "index": i,
                "result": "not_checked" if ok is None else "met" if ok else "not_met",
                "evidence": [] if ok is None else [{"file": file, "location": "1"}],
                "reason": reasons[i - 1] if reasons else f"item {i} ok",
            }
            for i, ok in enumerate(met, start=1)
        ]
        findings = [{"file": path, "reason": why} for path, why in (scope or {}).items()]
        answer = {"items": items, "scope_findings": findings}
        body = json.dumps(answer if product is None else {**answer, "product_problems": product})
        text = "Reviewed." if kind == "unreadable" else f"Reviewed.\n<review>{body}</review>"
        return self._write(
            [
                _init(REVIEW_TOOLS),
                _assistant([{"type": "text", "text": text}], tokens, "r1"),
                _result(text, tokens),
            ]
        )


@pytest.fixture
def transcripts(tmp_path: Path) -> Transcripts:
    return Transcripts(tmp_path / "transcripts")


# --- gates, clock, integrator ------------------------------------------------------------


def gate_result(name: GateName, status: GateStatus, failing: Sequence[str] = ()) -> GateResult:
    return GateResult(
        name=name,
        command=f"just {name}",
        status=status,
        exit_code=0 if status is GateStatus.PASSED else 1,
        duration_s=0.1,
        excerpt="" if status is GateStatus.PASSED else f"FAILED {' '.join(failing)}",
        failing_tests=tuple(failing),
        output_lines=3,
        output_truncated=False,
        log_path=None,
    )


PASSING = GateRun(tuple(gate_result(n, GateStatus.PASSED) for n in ("install", "lint", "test")))


def failing(*tests: str) -> GateRun:
    return GateRun(
        (
            gate_result("install", GateStatus.PASSED),
            gate_result("lint", GateStatus.PASSED),
            gate_result("test", GateStatus.FAILED, tests),
        )
    )


LINT_FAILING = GateRun(
    (
        gate_result("install", GateStatus.PASSED),
        gate_result("lint", GateStatus.FAILED),
        gate_result("test", GateStatus.PASSED),
    )
)
"""A lint failure: a different fingerprint from ``failing()``'s, so no ``no_progress``."""


def changing(count: int) -> list[GateRun]:
    """``count`` failing gate runs, each failing differently from the one before (lint,
    test, lint, …), so retries run out instead of stopping for no progress."""
    return [LINT_FAILING if i % 2 == 0 else failing("tests/t.py::test_a") for i in range(count)]


@dataclass
class FakeGates:
    """Returns ``runs`` in order (the last one repeats) and records each worktree."""

    runs: list[GateRun] = field(default_factory=lambda: [PASSING])
    calls: list[Path] = field(default_factory=list)

    def __call__(
        self,
        worktree: Path,
        commands: Mapping[str, str],
        timeouts: Mapping[str, float],
        log: Path,
        /,
        *,
        sandbox: Sandbox,
        on_gate: Callable[[str, tuple[GateResult, ...]], None] | None = None,
        log_root: Path | None = None,
        smoke_enabled: bool = True,
        status: Callable[[Path], Sequence[str]] | None = None,
        ui_pages: Sequence[DuePage] = (),
    ) -> GateRun:
        self.calls.append(worktree)
        return self.runs[min(len(self.calls) - 1, len(self.runs) - 1)]


class ManualClock:
    def __init__(self, now: datetime = datetime(2026, 10, 18, 9, 0, tzinfo=UTC)) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


class Merging:
    """The test integrator: merged, and marks the ticket done."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.commits: dict[str, list[str]] = {}
        """Each ticket's commit subjects on its run branch, at integration time."""

    def integrate(self, ctx: RunContext) -> IntegrationResult:
        self.calls.append(ctx.ticket_id)
        log = run_git(ctx.worktree.path, "log", "--format=%s", f"{ctx.worktree.base_sha}..HEAD")
        self.commits[ctx.ticket_id] = log.splitlines()
        apply_transition(ctx.project.name, ctx.ticket_id, "done", projects_dir=ctx.projects_dir)
        return IntegrationResult(IntegrationStatus.MERGED)


class Hooked:
    """An ``AgentRunner`` that calls ``before(policy)`` and then delegates to ``inner``."""

    def __init__(self, inner: AgentRunner, before: Callable[[AgentPolicy], None]) -> None:
        self.inner, self.before, self.name = inner, before, inner.name

    def detect(self) -> BackendInfo:
        return self.inner.detect()

    def run(
        self,
        prompt: str,
        policy: AgentPolicy,
        budget: Budget,
        *,
        model: str | None = None,
        on_event: EventCallback,
        on_raw: RawCallback | None = None,
        cancel: threading.Event,
    ) -> RunResult:
        self.before(policy)
        return self.inner.run(
            prompt, policy, budget, model=model, on_event=on_event, on_raw=on_raw, cancel=cancel
        )


# --- the project ------------------------------------------------------------------------

TICKET = """\
---
id: {id}
title: {title}
phase: 1
depends_on: [{deps}]
status: {status}
estimate_h: 1
---

## Scope
Add `hello()` to `hello.py`.

## Done when
- [ ] `hello()` exists in `hello.py`
- [ ] A test covers hello
- [ ] `just test` passes
"""


def write_ticket(
    workspace: Path, ticket_id: str, *, status: str = "ready", deps: Sequence[str] = ()
) -> None:
    text = TICKET.format(
        id=ticket_id, title=f"Say hello {ticket_id}", deps=", ".join(deps), status=status
    )
    (workspace / "tickets" / f"{ticket_id}-say-hello.md").write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path, isolated_git: None) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    run_git(path, "init", "--quiet", "-b", "main")
    # Written, not three `git config` calls: this runs for every test of the run loop.
    with (path / ".git" / "config").open("a", encoding="utf-8") as config:
        config.write("[user]\n\tname = SpoolHQ Tests\n\temail = tests@example.invalid\n")
        config.write("[commit]\n\tgpgsign = false\n")
    commit_file(path, "README.md", "# demo\n", "initial commit")
    return path


@pytest.fixture
def project(repo: Path, projects_dir: Path) -> Path:
    """Workspace ``demo`` with ready tickets T01, T02 and T03; its install command (run
    before the first implement, outside the fake gates) passes."""
    workspace = init_project("demo", repo, projects_dir=projects_dir).path
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.install = fake_tool_cmd("pass")
    save_project(settings, projects_dir=projects_dir)
    (workspace / "tickets").mkdir(exist_ok=True)
    for ticket_id in ("T01", "T02", "T03"):
        write_ticket(workspace, ticket_id)
    return workspace


@pytest.fixture
def worktrees(tmp_path: Path) -> Path:
    return tmp_path / "worktrees"


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture
def registry(project: Path, projects_dir: Path) -> Iterator[RunRegistry]:
    runs = RunRegistry.start(projects_dir, daemon_instance="test")
    yield runs
    runs.close()


LoopFactory = Callable[..., tuple[RunLoop, FakeGates]]


@pytest.fixture
def make_loop(
    registry: RunRegistry, projects_dir: Path, worktrees: Path, home: Path, clock: ManualClock
) -> Iterator[LoopFactory]:
    loops: list[RunLoop] = []

    def make(
        implementer: AgentRunner | Sequence[Path],
        reviewer: AgentRunner | Sequence[Path] = (),
        *,
        gates: Sequence[GateRun] = (PASSING,),
        integrator: Integrator | None = None,
    ) -> tuple[RunLoop, FakeGates]:
        fake_gates = FakeGates(list(gates))
        loop = RunLoop(
            registry,
            projects_dir=projects_dir,
            worktrees_dir=worktrees,
            home=home,
            agents=Agents(
                implementer if not isinstance(implementer, Sequence) else FakeRunner(implementer),
                reviewer if not isinstance(reviewer, Sequence) else FakeRunner(reviewer),
            ),
            integrator=integrator if integrator is not None else Merging(),
            clock=clock,
            gates=fake_gates,
            poll_s=3600,
        )
        loops.append(loop)
        return loop, fake_gates

    yield make
    for loop in loops:
        loop.close()

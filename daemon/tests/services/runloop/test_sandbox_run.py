"""The gates' sandbox in a run (T118): every project command goes through it, a broken one
refuses or pauses the run, and going without one is said."""

import json
import shlex
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from spoolhq.services.gates import (
    Bubblewrap,
    GateResult,
    GateStatus,
    SandboxError,
    Unsandboxed,
    run_gates,
)
from spoolhq.services.gates import sandbox as gate_sandboxes
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import LocalIntegrator, RunLoop, RunLoopError, locking, sandbox
from spoolhq.services.runloop.locking import missing_recipe
from spoolhq.services.runloop.machine import retries_used
from spoolhq.services.runloop.preinstall import stamp_path
from spoolhq.services.runs import AttemptKind, AttemptStatus, RunRegistry, RunStatus
from tests.conftest import UNSANDBOXED, commit_file, fake_tool_cmd, patch_module, run_git
from tests.services.runloop.conftest import PASSING, LoopFactory, Transcripts, changing
from tests.services.runloop.test_integration import hooked
from tests.services.runloop.test_machine import log_of, phases, run_once, ticket_status
from tests.services.runloop.test_quality import gates_json

pytestmark = pytest.mark.integration

REAL = sandbox.gate_sandbox  # conftest.py replaces it for every test

TOOL = """
import os, sys
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer
name, log = sys.argv[1:3]
with open(log, "a") as file:
    file.write(f"{name} {os.environ.get('SANDBOXED')}\\n")
print("ran")
if name == "lock":
    open("uv.lock", "w").write("locked")
if name == "format":
    open("formatted.txt", "w").write("x")
if name == "format_check":
    sys.exit(0 if os.path.exists("formatted.txt") else 1)
if name == "start":
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
    TCPServer.allow_reuse_address = True
    # Not HTTPServer: its reverse DNS lookup takes 35 s on a macOS runner.
    TCPServer(("127.0.0.1", int(sys.argv[3])), Handler).serve_forever()
"""
"""A project command that logs its name and whether it was started in the ``Spy``."""
COMMANDS = ("install", "lint", "test", "smoke", "format", "format_check", "lock", "start")
MANIFEST = '[project]\nname = "app"\ndependencies = ["httpx==0.28.1"]\n'


@dataclass(frozen=True)
class Spy(Unsandboxed):
    """Marks what it wraps, and from the ``breaks_at``-th command (1-based) can't start."""

    breaks_at: list[int] = field(default_factory=lambda: [10_000])
    calls: list[bool] = field(default_factory=list)

    def allows_network(self, gate: str) -> bool:
        return gate == "install"

    @contextmanager
    def wrap(
        self, argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], network: bool
    ) -> Iterator[tuple[list[str], dict[str, str]]]:
        if len(self.calls) + 1 >= self.breaks_at[0]:
            raise SandboxError("the gate sandbox can't start: bwrap: gone")
        self.calls.append(network)
        yield list(argv), {**env, "SANDBOXED": "yes"}


def use(monkeypatch: pytest.MonkeyPatch, chosen: Any) -> None:
    monkeypatch.setattr(sandbox, "gate_sandbox", lambda project, home: chosen)


@dataclass
class Everything:
    loop: RunLoop
    log: Path

    def ran(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def everything(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    projects_dir: Path,
    repo: Path,
    tmp_path: Path,
    git_identity: None,
) -> Everything:
    """A run that starts every kind of project command: main moves during the review, so the
    integration gates too."""
    (tmp_path / "shared").mkdir()
    tool, log = tmp_path / "shared" / "tool.py", tmp_path / "shared" / "ran.txt"
    tool.write_text(TOOL, encoding="utf-8")
    py = Path(sys.executable).as_posix()
    settings = load_project("demo", projects_dir=projects_dir)
    for name in COMMANDS:
        command = shlex.join([py, tool.as_posix(), name, log.as_posix()])
        setattr(settings.commands, name, command)
    settings.merge_policy.new_dependencies = "allow"
    settings.merge_policy.protected_paths = []
    save_project(settings, projects_dir=projects_dir)
    argv = [py, tool.as_posix(), "test", log.as_posix()]
    cases = [
        {"name": "a", "item": 1, "asserts": [1], "command": {"argv": argv, "stdout": "ran"}},
        {
            "name": "b",
            "item": 2,
            "asserts": [1],
            "http": {"method": "GET", "path": "/", "status": 200},
        },
    ]
    items = [{"item": n, "assertions": ["holds"]} for n in (1, 2)]
    text = f"items: {json.dumps(items)}\ncases: {json.dumps(cases)}\n"
    (repo / "tests" / "acceptance").mkdir(parents=True)
    commit_file(repo, "tests/acceptance/T01.yaml", f"ticket: T01\n{text}", "cases")
    reviews = [transcripts.review("approve") for _ in range(3)]
    reviewer, _ = hooked(reviews, lambda n: commit_file(repo, f"o{n}.py", "y = 1\n", "moved"))
    implement = [transcripts.implement({"pyproject.toml": MANIFEST, "hello.py": "x = 1\n"})]
    loop, _ = make_loop(implement * 3, reviewer, integrator=LocalIntegrator())
    loop.gates = run_gates
    return Everything(loop, log)


def test_every_project_command_of_a_run_goes_through_the_sandbox(
    everything: Everything, registry: RunRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = Spy("spy")
    use(monkeypatch, spy)
    run = run_once(everything.loop)
    assert log_of(registry).get_run(run.id).status is RunStatus.DONE
    ran = everything.ran()
    assert {line.split()[0] for line in ran} == set(COMMANDS)
    assert [line for line in ran if not line.endswith(" yes")] == []
    assert len(spy.calls) == len(ran)
    # Only these have the network: install, lock and the app acceptance calls.
    online = [line.split()[0] for line, net in zip(ran, spy.calls, strict=True) if net]
    assert set(online) == {"install", "lock", "start"}
    assert ran.count("install yes") >= 3  # preinstall, gates, merge


def test_the_lock_probe_goes_through_the_sandbox(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(locking, "sweep", lambda ctx: None)  # this ctx has no run
    spy = Spy("spy")
    ctx: Any = SimpleNamespace(
        worktree=SimpleNamespace(path=repo), sandbox=spy, flags=SimpleNamespace(cancel=None)
    )
    result = GateResult("install", "", GateStatus.FAILED, 1, 0.0, "", (), 0, False, None)
    assert missing_recipe(ctx, ["just", "lock"], result) == "lock"
    assert spy.calls == [True]


# --- a sandbox that can't start ---------------------------------------------------------


def _broken(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, how: str) -> str:
    use(monkeypatch, Bubblewrap(tmp_path / "home", tmp_path / "gate-cache"))
    if how == "missing":
        patch_module(monkeypatch, gate_sandboxes, "shutil", which=lambda name: None)
        return "`bwrap` is not on PATH"
    said = "bwrap: setting up uid map: Permission denied"
    failed = subprocess.CompletedProcess([], 1, "", said + "\n")
    patch_module(monkeypatch, gate_sandboxes, "shutil", which=lambda name: "bwrap")
    patch_module(monkeypatch, gate_sandboxes, "subprocess", run=lambda *a, **k: failed)
    return said


def _state(registry: RunRegistry, projects_dir: Path) -> tuple[object, ...]:
    log = log_of(registry)
    return (
        ticket_status(projects_dir),
        log.list_runs(),
        [event.id for event in log.events_since(0, limit=10_000)],
    )


@pytest.mark.parametrize("how", ["missing", "failing"])
def test_a_broken_sandbox_refuses_start_resume_and_unblock_and_changes_nothing(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    worktrees: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
) -> None:
    loop, _ = make_loop([transcripts.implement(outcome="error")] * 2)

    def refused(call: Callable[[], object]) -> None:
        before = _state(registry, projects_dir)
        with monkeypatch.context() as patch:
            said = _broken(patch, tmp_path, how)
            with pytest.raises(RunLoopError) as raised:
                call()
        for part in (said, "sudo dnf install bubblewrap", "sudo apt install", "AppArmor"):
            assert part in str(raised.value)
        assert _state(registry, projects_dir) == before

    refused(lambda: loop.start("demo"))
    assert not worktrees.exists()
    run_once(loop)
    assert ticket_status(projects_dir) == "blocked"
    refused(lambda: loop.unblock("demo", "T01", "try again"))

    use(monkeypatch, Spy("spy", breaks_at=[1]))
    loop.start("demo", "next", "T02")
    loop.wait("demo")
    assert log_of(registry).list_runs()[0].status is RunStatus.PAUSED
    refused(lambda: loop.resume("demo"))


@pytest.mark.parametrize("at", ["preinstall", "gates", "integration"])
def test_a_sandbox_that_breaks_during_a_run_pauses_it_and_costs_nothing(
    everything: Everything,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    at: str,
) -> None:
    # Preinstall and lock, then twice the five gates and acceptance's two commands with the
    # format repair between them: the 18th command is the first of the integration's gates.
    spy = Spy("spy", breaks_at=[{"preinstall": 1, "gates": 4, "integration": 18}[at]])
    use(monkeypatch, spy)
    main = run_git(repo, "rev-parse", "main")
    run = run_once(everything.loop)

    log = log_of(registry)
    paused = log.get_run(run.id)
    assert paused.status is RunStatus.PAUSED
    reason = "the gate sandbox can't start: bwrap: gone. Fix it, then resume"
    assert paused.reason == reason
    assert ticket_status(projects_dir) == "running"
    [attempt] = log.list_attempts(run.id)
    expected = AttemptStatus.APPROVED if at == "integration" else AttemptStatus.INTERRUPTED
    assert attempt.status is expected
    assert attempt.failure is None
    assert retries_used(log, run.id, AttemptKind.GATE_RETRY) == 0
    if at == "integration":
        assert run_git(repo, "rev-parse", "main") != main  # only the other person's commit
        assert not (repo / "hello.py").exists()

    before = len(everything.ran()) if everything.log.exists() else 0
    spy.breaks_at[0] = 10_000
    everything.loop.resume("demo")
    everything.loop.wait("demo")
    assert log.get_run(run.id).status is RunStatus.DONE
    assert (repo / "hello.py").is_file()
    # The merged code went through the gates before it reached main.
    assert "test yes" in everything.ran()[before:]


# --- no sandbox -------------------------------------------------------------------------


def test_disabled_runs_and_says_so(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sandbox, "gate_sandbox", REAL)
    settings = load_project("demo", projects_dir=projects_dir)
    settings.gates.sandbox.enabled = False
    save_project(settings, projects_dir=projects_dir)
    loop, _ = make_loop([transcripts.implement()], [transcripts.review("approve")])
    run = run_once(loop)
    assert log_of(registry).get_run(run.id).status is RunStatus.DONE
    reason = "gates.sandbox.enabled is false in project.yaml"
    assert gates_json(registry)["sandbox"] == {"kind": "none", "reason": reason}
    texts = [str(e.payload.get("text")) for e in log_of(registry).events_since(0, limit=10_000)]
    assert f"T01 attempt 1 · gates · ✓ passed · no sandbox: {reason}" in texts


def test_which_sandbox_a_project_gets(
    project: Path, projects_dir: Path, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    settings = load_project("demo", projects_dir=projects_dir)
    settings.gates.sandbox.network = ["test"]
    patch_module(monkeypatch, sandbox, "sys", platform="linux")
    cache = tmp_path / "xdg" / "spoolhq" / "gates" / "demo"
    assert REAL(settings, home) == Bubblewrap(home, cache, network=frozenset({"test"}))
    patch_module(monkeypatch, sandbox, "sys", platform="darwin")
    assert REAL(settings, home) == Unsandboxed(sandbox.UNSUPPORTED)


# --- the install stamp and the agent ----------------------------------------------------


def test_a_stamp_from_before_the_sandbox_installs_once_more(
    make_loop: LoopFactory, transcripts: Transcripts, projects_dir: Path, tmp_path: Path
) -> None:
    ran = tmp_path / "installs.txt"
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.install = fake_tool_cmd("append", ran.as_posix())
    save_project(settings, projects_dir=projects_dir)
    worktree: list[Path] = []

    def old_stamp(n: int) -> None:
        if n == 1:
            path = stamp_path(worktree[0])
            assert path.is_file()
            path.write_text(settings.commands.install or "", encoding="utf-8")

    implementer, _ = hooked([transcripts.implement() for _ in range(3)], old_stamp)
    before = implementer.before
    implementer.before = lambda policy: (worktree.append(policy.worktree), before(policy))[1]
    loop, _ = make_loop(implementer, [transcripts.review("approve")], gates=[*changing(2), PASSING])
    run_once(loop)
    assert ran.read_text(encoding="utf-8") == "ran\nran\n"  # first attempt, second, not third


@pytest.mark.parametrize("sandboxed", [True, False])
def test_the_implementer_is_told_where_the_gates_keep_its_tools(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sandboxed: bool,
) -> None:
    @dataclass(frozen=True)
    class Quiet(Bubblewrap):
        """Bubblewrap's settings without starting it, so this runs on every OS."""

        def problem(self, cwd: Path) -> str | None:
            return None

        @contextmanager
        def wrap(self, argv: Sequence[str], **kwargs: Any) -> Iterator[Any]:
            yield list(argv), kwargs["env"]

    chosen = Quiet(tmp_path / "home", tmp_path / "gate-cache") if sandboxed else UNSANDBOXED
    use(monkeypatch, chosen)
    loop, _ = make_loop([transcripts.implement()], [transcripts.review("approve")])
    run_once(loop)
    _, policy = loop.agents.implementer.calls[0]  # type: ignore[union-attr]
    data = tmp_path.resolve() / "gate-cache" / "data"
    homes = {"PNPM_HOME": data / "pnpm", "CARGO_HOME": data / "cargo"} if sandboxed else {}
    assert policy.tool_homes == homes
    assert policy.tool_env()["CARGO_NET_OFFLINE"] == "true"
    assert (str(data / "cargo" / "credentials.toml") in policy.denied_read_paths) is sandboxed
    _, reviewing = loop.agents.reviewer.calls[0]  # type: ignore[union-attr]
    assert reviewing.tool_homes == {} and reviewing.tool_env() == {}


@pytest.mark.skipif(sys.platform != "linux", reason="bubblewrap exists only on Linux")
def test_a_whole_run_in_the_real_sandbox(
    everything: Everything,
    registry: RunRegistry,
    projects_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sandbox, "gate_sandbox", REAL)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    settings = load_project("demo", projects_dir=projects_dir)
    # The tool and its log are outside the worktree, where only write_paths reach.
    settings.gates.sandbox.write_paths = [str(tmp_path / "shared")]
    save_project(settings, projects_dir=projects_dir)
    run = run_once(everything.loop)
    log = log_of(registry)
    assert log.get_run(run.id).status is RunStatus.DONE, log.get_run(run.id).reason
    assert gates_json(registry)["sandbox"] == {"kind": "bubblewrap"}
    assert "gates" in phases(log, run.id)
    assert {line.split()[0] for line in everything.ran()} == set(COMMANDS)

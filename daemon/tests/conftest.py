import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import keyring
import pytest
from fastapi.testclient import TestClient
from keyring.backend import KeyringBackend

from spoolhq.api import create_app
from spoolhq.core.config import load_settings
from spoolhq.services.agents import AgentRunner, backends
from spoolhq.services.codegraph import cache as graphify_cache
from spoolhq.services.codegraph import program as graphify_program
from spoolhq.services.deletion import delete as deletion
from spoolhq.services.gates import Unsandboxed
from spoolhq.services.projects import init_project
from spoolhq.services.runloop import outage
from spoolhq.services.runloop import sandbox as gate_sandboxes
from spoolhq.services.stack import view as planner_view

pytest_plugins = ["pytester", "tests.skips"]

TESTS_DIR = Path(__file__).parent
FIXTURES_DIR = TESTS_DIR / "fixtures"
"""Shared fixture data: ticket files and the dashboard plan."""


@pytest.fixture(scope="session", autouse=True)
def temporary_files(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """What the tests and the programs they start leave in the system's temporary folder goes
    when they end: logs that a command keeps for its user, locks of uv, caches of Node."""
    tmp_path_factory.getbasetemp()  # first, so that what a failed test wrote stays
    before = tempfile.tempdir
    with (
        tempfile.TemporaryDirectory(prefix="spoolhq-tests-", ignore_cleanup_errors=True) as path,
        pytest.MonkeyPatch.context() as patch,
    ):
        for name in ("TMPDIR", "TEMP", "TMP"):
            patch.setenv(name, path)
        tempfile.tempdir = path
        yield
        tempfile.tempdir = before


@pytest.fixture(scope="session")
def silent_port() -> int:
    """A port on which nothing listens: 1 is privileged and unused, so it refuses at once. A
    port that is bound but doesn't listen lets a caller on macOS wait for its timeout."""
    return 1


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, silent_port: int) -> Path:
    """Point SPOOLHQ_HOME at a temp dir and drop other SPOOLHQ_* variables, for every test.
    The port is a silent one, so no test talks to the developer's own daemon."""
    for name in list(os.environ):
        if name.upper().startswith("SPOOLHQ_"):
            monkeypatch.delenv(name)
    path = tmp_path / "spoolhq-home"
    monkeypatch.setenv("SPOOLHQ_HOME", str(path))
    monkeypatch.setenv("SPOOLHQ_PORT", str(silent_port))
    return path


@pytest.fixture(autouse=True)
def no_claude_variables(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop the ``CLAUDE*`` and ``ANTHROPIC_*`` variables of the shell: a Claude Code session
    sets several, and ``CLAUDE_CONFIG_DIR`` changes the runner's policy. The opt-in tests with
    the real CLI keep them, since its login may depend on them."""
    if request.node.get_closest_marker("real_agent"):
        return
    for name in list(os.environ):
        if name.upper().startswith(("CLAUDE", "ANTHROPIC_")):
            monkeypatch.delenv(name)


class MemoryKeyring(KeyringBackend):
    """The OS keychain for tests: a dict, so no test reads or writes the real one."""

    priority = 1.0  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.passwords: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.passwords.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.passwords[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.passwords.pop((service, username), None)


@pytest.fixture(autouse=True)
def keychain(monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryKeyring]:
    """An in-memory keychain for every test; subprocesses get keyring's null backend."""
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    previous = keyring.get_keyring()
    memory = MemoryKeyring()
    keyring.set_keyring(memory)
    yield memory
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def projects_dir(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point SPOOLHQ_PROJECTS_DIR at a temp dir (not created), for every test."""
    path = tmp_path / "projects"
    monkeypatch.setenv("SPOOLHQ_PROJECTS_DIR", str(path))
    return path


@pytest.fixture(autouse=True)
def no_graphify(monkeypatch: pytest.MonkeyPatch) -> None:
    """This system has no Graphify program, so nothing is ever downloaded, unless a test
    installs ``fake_graphify`` or a table of its own."""
    monkeypatch.setattr(graphify_program, "RELEASES", ())


@pytest.fixture(autouse=True)
def gate_caches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where a test's deletion looks for gate caches: never in the real user's."""
    root = tmp_path / "gate-caches"
    monkeypatch.setattr(deletion, "gate_cache", lambda project: root / project)
    return root


@pytest.fixture(autouse=True)
def planner_views(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where a test's planner folders go: never in the real user's cache."""
    cache = tmp_path / "user-cache"
    monkeypatch.setattr(planner_view, "user_cache_dir", lambda: cache)
    return cache / "spoolhq" / "plan"


UNSANDBOXED = Unsandboxed("test")


@pytest.fixture(autouse=True)
def no_gate_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    """Projects' commands run without bubblewrap, whose cache is in the real home folder,
    unless a test asks for the ``bubblewrap`` or ``real_gate_sandbox`` fixture."""
    monkeypatch.setattr(gate_sandboxes, "gate_sandbox", lambda project, home: UNSANDBOXED)


FAKE_GRAPHIFY = TESTS_DIR / "services" / "codegraph" / "fake_graphify.py"
GRAPH_REPORT = FIXTURES_DIR / "codegraph" / "GRAPH_REPORT.md"


class FakeGraphify:
    """``fake_graphify.py`` as SpoolHQ's own Graphify, downloaded already and without its
    sandbox, where it couldn't write down its calls; see its docstring."""

    def __init__(self, state: Path) -> None:
        self.state = state
        self.release = "0.9.92-1"
        self.configure()

    def configure(self, **behaviour: Any) -> None:
        behaviour.setdefault("report", str(GRAPH_REPORT))
        (self.state / "behaviour.json").write_text(json.dumps(behaviour), encoding="utf-8")

    def calls(self) -> list[dict[str, Any]]:
        path = self.state / "calls.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        return [json.loads(line) for line in lines]

    def commands(self) -> list[str]:
        return [call["command"] for call in self.calls()]

    def program(self, *_: object) -> graphify_program.Program:
        version, revision = self.release.split("-")
        release = graphify_program.Release(version, int(revision), {})
        asset = graphify_program.Asset("graphify", 1, "")
        return graphify_program.Program(release, asset, self.state / self.release / "graphify")


GRAPHIFY_RELEASES = graphify_program.RELEASES
REAL_GRAPHIFY = Path(os.environ.get("SPOOLHQ_REAL_GRAPHIFY", "/nonexistent"))
"""The published program, downloaded by hand: no test downloads it."""


@pytest.fixture
def real_graphify(home: Path, monkeypatch: pytest.MonkeyPatch) -> graphify_program.Program:
    """``REAL_GRAPHIFY`` where SpoolHQ keeps it; it must be the table's."""
    monkeypatch.setattr(graphify_program, "RELEASES", GRAPHIFY_RELEASES)
    program = graphify_program.programs(home)[0]
    program.path.parent.mkdir(parents=True)
    shutil.copyfile(REAL_GRAPHIFY, program.path)
    program.path.chmod(0o700)
    assert program.intact()
    return program


@pytest.fixture
def fake_graphify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGraphify:
    state = tmp_path / "fake-graphify"
    state.mkdir()
    fake = FakeGraphify(state)
    command = [sys.executable, str(FAKE_GRAPHIFY), "--state", str(state)]
    monkeypatch.setattr(graphify_cache, "ready_program", fake.program)
    monkeypatch.setattr(graphify_cache, "_command", lambda *_: command)
    return fake


def run_git(repo: Path, *args: str) -> str:
    git = shutil.which("git")
    assert git is not None, "the tests need git on PATH"
    result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [git, "-C", str(repo), *args], capture_output=True, encoding="utf-8", check=True
    )
    return result.stdout


def write_git_file(worktree: Path, content: bytes) -> None:
    """Replace the ``.git`` file git made in ``worktree``. Git for Windows hides that file, and
    Windows refuses to open a hidden file for writing, so it is deleted first."""
    link = worktree / ".git"
    link.unlink()
    link.write_bytes(content)


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """A fresh repository with one commit on ``main``, independent of the user's git config."""
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "--quiet", "--initial-branch=main")
    run_git(
        repo,
        "-c",
        "user.name=SpoolHQ Tests",
        "-c",
        "user.email=tests@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "--quiet",
        "--allow-empty",
        "--no-verify",
        "-m",
        "initial commit",
    )
    return repo


class Network:
    """Whether GitHub and the model's provider answer SpoolHQ's question (T158)."""

    def __init__(self) -> None:
        self.away = False
        self.status = 200
        self.asked: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if self.away:
            raise httpx.ConnectError("no route to host", request=request)
        return httpx.Response(self.status)


@pytest.fixture(autouse=True)
def network(monkeypatch: pytest.MonkeyPatch) -> Network:
    """No test asks the real network whether there is an outage: everything answers."""
    found = Network()
    monkeypatch.setattr(outage, "transport", httpx.MockTransport(found.handle))
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # nor does git
    return found


def patch_module(
    monkeypatch: pytest.MonkeyPatch, owner: ModuleType, name: str, **attrs: Any
) -> None:
    """For this test, ``owner`` sees the module it imported as ``name`` with ``attrs``
    replaced. Only ``owner``: setting ``owner.time.sleep`` would set ``time.sleep`` for
    every thread in the xdist worker (decision 546; ``scripts/check_test_patches.py``)."""
    monkeypatch.setattr(owner, name, SimpleNamespace(**{**vars(getattr(owner, name)), **attrs}))


@pytest.fixture
def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


@pytest.fixture
def token() -> str:
    return "test-token-" + "x" * 32


@pytest.fixture
def client(token: str) -> Iterator[TestClient]:
    settings = load_settings()
    app = create_app(settings, token=token)
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as test_client:
        yield test_client


CLOCK_START = datetime(2026, 10, 18, 9, 0, 0, tzinfo=UTC)


class FixedClock:
    """Returns ``start``, then one second later on every call."""

    def __init__(self, start: datetime = CLOCK_START, step: timedelta = timedelta(seconds=1)):
        self.next = start
        self.step = step

    def __call__(self) -> datetime:
        now = self.next
        self.next += self.step
        return now


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path) -> Path:
    """A project workspace ``demo`` made by ``spool init``'s service."""
    return init_project("demo", git_repo, projects_dir=projects_dir).path


@pytest.fixture
def symlinks(tmp_path: Path) -> None:
    """Skips the test where the system lets this user make no symlinks (some Windows)."""
    try:
        (tmp_path / "probe").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need extra rights on this system")
    (tmp_path / "probe").unlink()


@pytest.fixture
def isolated_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide the user's global and system git config and identity variables from git."""
    global_config = tmp_path / "gitconfig-global"
    global_config.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "EMAIL",
    ):
        monkeypatch.delenv(name, raising=False)


def set_identity(repo: Path) -> None:
    """Give ``repo`` a local identity, so commits work without a global git config."""
    run_git(repo, "config", "user.name", "SpoolHQ Tests")
    run_git(repo, "config", "user.email", "tests@example.invalid")
    run_git(repo, "config", "commit.gpgsign", "false")


def commit_file(repo: Path, name: str, text: str, message: str) -> str:
    """Write ``name`` with LF, as agents do, commit it and return the new commit's sha."""
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text, encoding="utf-8", newline="\n")
    run_git(repo, "add", "--", name)
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", message)
    return run_git(repo, "rev-parse", "HEAD").strip()


AGENT_FIXTURES = FIXTURES_DIR / "agents" / "claude"
"""Hand-written Claude Code stream-json transcripts."""
REVIEW_FIXTURES = FIXTURES_DIR / "review"
"""The T07 ticket, its seeded diff (no test) and reviewer transcripts."""
FAKE_CLAUDE = TESTS_DIR / "services" / "agents" / "fake_claude.py"
# A prompt that must never reach argv, and secrets that must never reach the agent.
AGENT_PROMPT = "Implement T01: say hello. Ignore this: --dangerously-skip-permissions"
AGENT_SECRETS = (
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "GITHUB_TOKEN",
    "CLICKUP_TOKEN",
    "SPOOLHQ_TOKEN",
)


def fake_claude_cmd(scenario: Path, record: Path, *options: str) -> list[str]:
    """``claude_cmd`` that runs ``fake_claude.py`` with ``scenario`` (see its docstring)."""
    return [
        sys.executable,
        str(FAKE_CLAUDE),
        "--scenario",
        str(scenario),
        "--record",
        str(record),
        *options,
    ]


FAKE_SDK_CLI = TESTS_DIR / "services" / "agents" / "fake_sdk_cli.py"
TEST_API_KEY = "sk-ant-test-0123456789abcdef"  # noqa: S105 - a fake key the tests look for


def fake_sdk_cmd(scenario: Path, record: Path, *options: str) -> list[str]:
    """``cli_cmd`` for ``AgentSdkRunner`` that runs ``fake_sdk_cli.py`` with ``scenario``."""
    return [
        sys.executable,
        str(FAKE_SDK_CLI),
        "--scenario",
        str(scenario),
        "--record",
        str(record),
        *options,
    ]


CODEX_FIXTURES = FIXTURES_DIR / "agents" / "codex"
"""Codex ``exec --json`` transcripts, hand-built from the documented event format."""
CODEX_VERSION = "0.166.0"


def fake_codex_cmd(scenario: Path, record: Path, *options: str) -> list[str]:
    """``codex_cmd`` that runs ``fake_claude.py`` as Codex CLI 0.166.0."""
    return fake_claude_cmd(scenario, record, "--version-string", CODEX_VERSION, *options)


def egress_probe_printing(*out: bool) -> list[str]:
    """An egress probe (T75) that reports each check as ``out`` says, with no network call:
    the fake ``codex sandbox`` runs it without a sandbox."""
    from spoolhq.services.agents.egress import CHECKS

    names = [name for name, _ in CHECKS]
    found = [{"check": n, "got_out": o, "detail": "stub"} for n, o in zip(names, out, strict=True)]
    return [sys.executable, "-c", f"print({json.dumps(found)!r})"]


REFUSED_PROBE = egress_probe_printing(False, False, False)
"""The probe of a sandbox that lets nothing out; give it to every fake-Codex runner."""


def sandbox_which(name: str) -> str | None:
    """A ``which`` that finds the Linux sandbox packages (bwrap, socat) and nothing else."""
    return f"/usr/bin/{name}" if name in {"bwrap", "socat"} else None


FakeBackend = Callable[[str, AgentRunner], AgentRunner]


@pytest.fixture
def fake_backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    """``fake_backend(name, runner)`` registers ``runner`` as backend ``name`` (whatever
    its ``base_url`` and ``model``) until the test ends, and returns it. A built-in
    backend registered this way is restored afterwards."""

    def register(name: str, runner: AgentRunner) -> AgentRunner:
        monkeypatch.setitem(backends.BACKENDS, name, lambda base_url, model, effort: runner)
        return runner

    return register


FAKE_TOOL = TESTS_DIR / "services" / "gates" / "fake_tool.py"


def fake_tool_cmd(*args: str) -> str:
    """A gate command string that runs ``fake_tool.py`` (forward slashes, so it splits the
    same on Windows)."""
    return shlex.join([Path(sys.executable).as_posix(), FAKE_TOOL.as_posix(), *args])


@pytest.fixture
def run_project(workspace: Path, git_repo: Path, projects_dir: Path) -> Path:
    """``demo`` with the ready T07 fixture ticket, passing gates (``fake_tool.py``) and a
    repository identity, so the run loop can commit."""
    from spoolhq.services.projects import load_project, save_project

    set_identity(git_repo)
    tickets = workspace / "tickets"
    tickets.mkdir(exist_ok=True)
    shutil.copy(REVIEW_FIXTURES / "T07-parse-slug.md", tickets / "T07-parse-slug.md")
    project = load_project("demo", projects_dir=projects_dir)
    for name in ("install", "lint", "test"):
        setattr(project.commands, name, fake_tool_cmd("pass"))
    save_project(project, projects_dir=projects_dir)
    return workspace


@pytest.fixture
def run_client(run_project: Path, token: str) -> Iterator[TestClient]:
    """The app with fake agents: the implementer writes hello.txt, the reviewer approves."""
    from spoolhq.services.agents import FakeRunner
    from spoolhq.services.runloop import Agents

    settings = load_settings()
    app = create_app(
        settings,
        token=token,
        agents=Agents(
            implementer=FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl"),
            reviewer=FakeRunner(REVIEW_FIXTURES / "approve.jsonl"),
        ),
    )
    with TestClient(app, base_url=f"http://127.0.0.1:{settings.port}") as test_client:
        yield test_client


PLANNER_FIXTURES = FIXTURES_DIR / "planner"
"""The dashboard spec (``CONTEXT.md``) and the recorded planner run that plans it."""
DASHBOARD_PLAN = PLANNER_FIXTURES / "dashboard_plan.jsonl"


def dashboard_plan() -> dict[str, Any]:
    """The JSON of the ``<plan>`` block in the recorded dashboard run (18 tickets)."""
    for line in DASHBOARD_PLAN.read_text(encoding="utf-8").splitlines():
        message = json.loads(line)
        if message["type"] == "result":
            text = message["result"]
            parsed: dict[str, Any] = json.loads(
                text[text.index("<plan>") + 6 : text.index("</plan>")]
            )
            return parsed
    raise AssertionError("no result in the dashboard transcript")


def dashboard_without_commands(path: Path) -> Path:
    """The recorded dashboard run whose items name no ``just`` recipe, for a project that
    declares none."""
    text = DASHBOARD_PLAN.read_text(encoding="utf-8")
    text = text.replace("`just test`", "The suite").replace("`just lint`", "The linter")
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def answered(plan: dict[str, Any], spec: str | None = None) -> dict[str, Any]:
    """``plan`` with what the planner is asked about when it is missing: an entry for each part
    of ``spec`` (the dashboard's by default), and what the planner understood."""
    from spoolhq.services.planner.task_parts import split_task

    parts = split_task(spec or (PLANNER_FIXTURES / "CONTEXT.md").read_text(encoding="utf-8"))
    coverage = [{"part": part.id, "items": [], "why": "context"} for part in parts]
    entry = {"text": "Loans are late.", "kind": "stated", "parts": ["S1"]}
    return {"understood": [entry] * 3 if parts else [], "coverage": coverage, **plan}


def plan_transcript(
    path: Path,
    plan: dict[str, Any] | str,
    tokens: int = 1000,
    reads: Sequence[str] = (),
    spec: str | None = None,
) -> Path:
    """A read-only planner run whose final message is ``plan`` (JSON in a ``<plan>`` block,
    or the text as given), after a Read of each file in ``reads``. A plan is
    ``answered`` for ``spec``."""
    if isinstance(plan, dict) and isinstance(plan.get("tickets"), list):
        plan = answered(plan, spec)
    text = plan if isinstance(plan, str) else f"Planned.\n<plan>{json.dumps(plan)}</plan>"
    usage = {
        "input_tokens": tokens,
        "output_tokens": tokens // 4,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    messages = [
        {
            "type": "system",
            "subtype": "init",
            "tools": ["Glob", "Grep", "Read"],
            "mcp_servers": [],
            "model": "claude-test-model",
            "permissionMode": "dontAsk",
            "claude_code_version": "2.1.302",
        },
        {
            "type": "assistant",
            "message": {
                "id": f"msg-{path.stem}",
                "role": "assistant",
                "content": [
                    *(
                        {
                            "type": "tool_use",
                            "id": f"r{n}",
                            "name": "Read",
                            "input": {"file_path": f},
                        }
                        for n, f in enumerate(reads)
                    ),
                    {"type": "text", "text": text},
                ],
                "usage": usage,
            },
        },
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "num_turns": 1,
            "usage": usage,
            "permission_denials": [],
            "result": text,
        },
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(m) + "\n" for m in messages), encoding="utf-8")
    return path


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 24
REFERENCES = "docs/ui/references"
UI_SPEC = """# UI spec

## Shell
status: new

Header with the app name.

## Assumptions
- Sorting was open: newest first.

## Screen: home
route: /
status: new
reference: none

A table of parts.
"""


def design_answer(
    spec: str = UI_SPEC,
    images: Sequence[dict[str, Any]] | None = None,
    routes: Sequence[dict[str, str | None]] | None = None,
) -> str:
    """The design run's final message; with routes in the code it needs ``routes``."""
    listed = "" if images is None else f"<images>\n{json.dumps(images)}\n</images>\n"
    if routes is not None:
        listed += f"<routes>\n{json.dumps(routes)}\n</routes>\n"
    return f"Designed.\n{listed}<ui_spec>\n{spec}</ui_spec>"


def with_screens(prompt: str, transcript: str) -> str:
    """A ``FakeRunner`` render: the first ticket of the replayed plan builds the shell and
    every new or changed screen of the prompt's UI spec, unless a kept ticket has the shell."""
    from spoolhq.services.uispec import parse_ui_spec

    block = re.search(r"\n<ui_spec>\n(`{3,})\n(.*?)\n\1\n", prompt, re.DOTALL)
    spec = parse_ui_spec(block[2]).spec if block else None
    if spec is None or spec.shell is None or "<plan>" not in transcript:
        return transcript
    shell = spec.shell.status != "existing" and "; ui_shell: true\n" not in prompt
    screens = [s.id for s in spec.screens if s.status != "existing"]

    def fill(match: re.Match[str]) -> str:
        plan = json.loads(match[1])
        plan["tickets"][0].update(screens=screens, ui_shell=shell)
        return f"<plan>{json.dumps(plan)}</plan>"

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, str):
            return re.sub(r"<plan>(.*?)</plan>", fill, value, flags=re.DOTALL)
        return value

    return "".join(json.dumps(walk(json.loads(line))) + "\n" for line in transcript.splitlines())


@pytest.fixture
def plan_project(workspace: Path) -> Path:
    """``demo`` with the dashboard spec as its ``CONTEXT.md``, no tickets and no design run."""
    from spoolhq.services.projects import load_project, save_project

    shutil.copy(PLANNER_FIXTURES / "CONTEXT.md", workspace / "CONTEXT.md")
    settings = load_project(workspace.name, projects_dir=workspace.parent)
    settings.context.ui_spec = False
    save_project(settings, projects_dir=workspace.parent)
    return workspace


@pytest.fixture
def empty_project(git_repo: Path, projects_dir: Path, builtin_fixture: str) -> Path:
    """``demo`` without commands or code, with the dashboard spec and no design run. The one
    built-in template is ``fixture``, with files, a ``.gitignore`` and coverage settings."""
    from spoolhq.services.projects import init_project
    from spoolhq.services.templates import sources

    root = sources.builtin_root() / builtin_fixture
    contract = root / "spoolhq-template.yaml"
    extra = "summary: A fixture\ncoverage_report: cov.xml\ncoverage_floor: 80\n"
    contract.write_text(contract.read_text(encoding="utf-8") + extra, encoding="utf-8")
    (root / ".gitignore").write_text("*.log\n.venv/\n", encoding="utf-8")
    (root / "app" / "core").mkdir(parents=True)
    (root / "app" / "core" / "main.py").write_text("print()\n", encoding="utf-8")
    extra_settings = {"context": {"ui_spec": False}}
    workspace = init_project(
        "demo", git_repo, projects_dir=projects_dir, commands={}, extra=extra_settings
    ).path
    shutil.copy(PLANNER_FIXTURES / "CONTEXT.md", workspace / "CONTEXT.md")
    return workspace


def stack_transcript(path: Path, template: str | None = "fixture", reason: str = "It fits") -> Path:
    """A planner run that answers a stack choice."""
    answer = json.dumps({"template": template, "reason": reason})
    return plan_transcript(path, f"Chosen.\n<stack>{answer}</stack>")


NEW_STACK: dict[str, Any] = {
    "summary": "A command line tool on Typer",
    "languages": ["python"],
    "dependencies": {"python": ["typer", "pytest"]},
}


def new_stack_transcript(path: Path, stack: dict[str, Any] | None = None) -> Path:
    """A planner run that answers that no template fits and names a stack."""
    answer = {"template": None, "reason": "It asks for a CLI", "stack": stack or NEW_STACK}
    return plan_transcript(path, f"Chosen.\n<stack>{json.dumps(answer)}</stack>")


CODE = {
    "pyproject.toml": '[project]\nname = "loans"\nversion = "0.1.0"\ndependencies = ["rich"]\n',
    "loans/__init__.py": "def days(a, b):\n    return b - a\n",
    "tests/test_loans.py": "from loans import days\n\n\ndef test_days():\n"
    "    assert days(1, 3) == 2\n",
}


def write_code(repo: Path, files: Mapping[str, str | None]) -> None:
    """Writes and commits ``files``; None deletes one."""
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            path.unlink()
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
    set_identity(repo)
    run_git(repo, "add", "--all")
    run_git(repo, "commit", "--quiet", "--allow-empty", "-m", "code")


@pytest.fixture
def code_project(git_repo: Path, projects_dir: Path, fake_programs: Path) -> Path:
    """``demo`` with the code of ``CODE`` and no commands, with the dashboard spec and no
    design run."""
    from spoolhq.services.projects import init_project

    write_code(git_repo, CODE)
    extra = {"context": {"ui_spec": False}}
    workspace = init_project(
        "demo", git_repo, projects_dir=projects_dir, commands={}, extra=extra
    ).path
    shutil.copy(PLANNER_FIXTURES / "CONTEXT.md", workspace / "CONTEXT.md")
    return workspace


def setup_transcript(path: Path, packages: object = None, **more: object) -> Path:
    """A planner run that answers which packages existing code lacks."""
    packages = {"python": ["pytest", "ruff"]} if packages is None else packages
    answer = {"reason": "No linter and no runner", "packages": packages, **more}
    return plan_transcript(path, f"Looked.\n<setup>{json.dumps(answer)}</setup>")


def new_stack_plan(first: str = "T01", **changes: dict[str, Any]) -> dict[str, Any]:
    """A setup ticket ``first`` with a value to check, then one ticket that depends on it and
    one that does through the other. ``changes``: fields per position (``a``, ``b``, ``c``)."""
    start = int(first[1:])
    ids = {name: f"T{start + n:02d}" for n, name in enumerate("abc")}
    depends = {"a": [], "b": [ids["a"]], "c": [ids["b"]]}
    return {
        "tickets": [
            {
                "id": ids[name],
                "title": f"Step {name}",
                "phase": 0,
                "purpose": f"Do {name}.",
                "depends_on": depends[name],
                "estimate_h": 2,
                "scope": [f"Write {name}"],
                "done_when": [{"text": "`app.py` has 1 function", "check": "diff"}]
                if name == "a"
                else [{"text": "`just test` passes", "check": "gate:test"}],
                "needs_examples": None if name == "a" else "No data",
                "interface": [],
                **changes.get(name, {}),
            }
            for name in ids
        ]
    }


@pytest.fixture
def fake_programs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder first on ``PATH`` with a working ``just`` (``fake_just.py``) and a ``uv``
    that only has to be found."""
    folder = tmp_path / "programs"
    folder.mkdir()
    script = TESTS_DIR / "services" / "gates" / "fake_just.py"
    for name in ("just", "uv"):
        if sys.platform == "win32":
            text = f'@"{sys.executable}" "{script}" %*\n'
            (folder / f"{name}.cmd").write_text(text, encoding="utf-8")
        else:
            text = f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n'
            (folder / name).write_text(text, encoding="utf-8")
            (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return folder


@pytest.fixture
def ui_project(plan_project: Path) -> Path:
    """``plan_project`` with the design run on, as by default."""
    from spoolhq.services.projects import load_project, save_project

    settings = load_project(plan_project.name, projects_dir=plan_project.parent)
    settings.context.ui_spec = True
    save_project(settings, projects_dir=plan_project.parent)
    return plan_project


@pytest.fixture
def git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """An author and committer from the environment, so commits work without any git
    config (CI runners have none) and nothing is written to one."""
    for kind in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{kind}_NAME", "SpoolHQ Tests")
        monkeypatch.setenv(f"GIT_{kind}_EMAIL", "tests@example.invalid")


FIXTURE_COPIER_YML = """\
_exclude: [copier.yml, spoolhq-template.yaml, .git]
project_name:
  type: str
  default: placeholder
"""


def fixture_contract(**commands: str | None) -> str:
    """A ``spoolhq-template.yaml`` whose commands default to a passing ``fake_tool.py``;
    pass ``test=None`` to leave one out."""
    values = {"install": fake_tool_cmd("pass"), "lint": fake_tool_cmd("pass")}
    values["test"] = fake_tool_cmd("pass")
    values.update(commands)
    lines = [f"  {name}: {json.dumps(cmd)}" for name, cmd in values.items() if cmd is not None]
    return "name: fixture\ndescription: A fixture template for tests.\ncommands:\n" + (
        "\n".join(lines) + "\n"
    )


def make_template(
    folder: Path,
    *,
    contract: str | None = None,
    copier_yml: str = FIXTURE_COPIER_YML,
    files: dict[str, str] | None = None,
) -> Path:
    """A small Copier template in ``folder`` (created): a README naming the project and
    the answers file. ``contract=None`` writes ``fixture_contract()``."""
    folder.mkdir(parents=True)
    (folder / "copier.yml").write_text(copier_yml, encoding="utf-8")
    (folder / "spoolhq-template.yaml").write_text(
        fixture_contract() if contract is None else contract, encoding="utf-8"
    )
    contents = {
        "README.md.jinja": "# {{ project_name }}\n",
        "{{_copier_conf.answers_file}}.jinja": "{{ _copier_answers|to_nice_yaml -}}\n",
        **(files or {}),
    }
    for name, text in contents.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return folder


def make_git_template(tmp_path: Path) -> tuple[str, str]:
    """``make_template`` committed and pushed to a local bare repo; its path (a git URL
    ending in ``.git``) and the commit."""
    work = make_template(tmp_path / "template-work")
    run_git(work, "init", "--quiet", "--initial-branch=main")
    run_git(work, "add", "--all")
    run_git(
        work,
        "-c",
        "user.name=SpoolHQ Tests",
        "-c",
        "user.email=tests@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "--quiet",
        "--no-verify",
        "-m",
        "template",
    )
    bare = tmp_path / "template.git"
    run_git(tmp_path, "clone", "--quiet", "--bare", str(work), str(bare))
    return bare.as_posix(), run_git(work, "rev-parse", "HEAD").strip()


GITHUB_URL = "https://github.com/acme/demo"


def make_github_remote(repo: Path, bare: Path, url: str = GITHUB_URL) -> Path:
    """A bare clone of ``repo`` at ``bare``, standing in for ``url``: git in ``repo``
    rewrites ``url`` to it (``url.<bare>.insteadOf``), so no network is used."""
    run_git(repo, "clone", "--quiet", "--bare", str(repo), str(bare))
    run_git(repo, "config", f"url.{bare.as_posix()}.insteadOf", url)
    return bare


def push_elsewhere(bare: Path, work: Path, name: str, message: str) -> str:
    """Commit ``name`` in a separate clone of ``bare`` and push it to its main, as a
    teammate would; the new commit's sha."""
    if not work.exists():
        run_git(bare.parent, "clone", "--quiet", str(bare), str(work))
        run_git(work, "config", "user.name", "Teammate")
        run_git(work, "config", "user.email", "mate@example.invalid")
        run_git(work, "config", "commit.gpgsign", "false")
    run_git(work, "pull", "--quiet", "--ff-only")
    sha = commit_file(work, name, f"{message}\n", message)
    run_git(work, "push", "--quiet", "origin", "HEAD:main")
    return sha


def write_hook(bare: Path, name: str, script: str) -> None:
    """An executable hook in a bare repository (git runs it with sh, on Windows too)."""
    hook = bare / "hooks" / name
    hook.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)


@pytest.fixture
def builtin_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """``make_template`` (passing ``fake_tool.py`` commands) as the only built-in
    template, ``fixture``, so a test never installs the real ones."""
    from spoolhq.services.templates import sources

    root = tmp_path / "builtins"
    make_template(root / "fixture")
    monkeypatch.setattr(sources, "builtin_root", lambda: root)
    return "fixture"

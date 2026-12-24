"""fastapi-react's ``just smoke`` on a real generated project: it passes fresh, fails
with a named cause, writes only ignored files and leaves no process or port behind.

Opt-in (``SPOOLHQ_TEMPLATE_SMOKE=1``): it needs uv, pnpm, Node, just and the network.
The ``Template smoke`` workflow runs it on Linux, macOS and Windows.
"""

import os
import re
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from spoolhq.services.gates import (
    DEFAULT_TIMEOUTS,
    Bubblewrap,
    GateStatus,
    run_gates,
    try_command,
)
from spoolhq.services.templates import check_template
from spoolhq.services.templates.contract import load_contract
from spoolhq.services.templates.generate import init_repo, render
from spoolhq.services.templates.sources import open_template
from tests.conftest import UNSANDBOXED

pytestmark = [
    pytest.mark.integration,
    pytest.mark.template_smoke,
    pytest.mark.skipif(
        os.environ.get("SPOOLHQ_TEMPLATE_SMOKE") != "1", reason="needs SPOOLHQ_TEMPLATE_SMOKE=1"
    ),
]

TEMPLATE = "fastapi-react"
ITEMS_ROUTER = "backend/app/api/routers/items.py"
HEALTH_ROUTER = "backend/app/api/routers/health.py"
APP = "frontend/src/app/App.tsx"


def run(argv: list[str], cwd: Path, timeout: float = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argument lists
        argv,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One generated, committed and installed project the cases below modify in turn."""
    path = tmp_path_factory.mktemp("smoke") / "demo"
    with open_template(TEMPLATE, None) as template:
        render(template, path, "demo")
    init_repo(path, "main", None)
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    assert run(["git", *identity, "commit", "-qm", "init"], path).returncode == 0
    installed = run(["just", "install"], path)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    return path


@pytest.fixture
def clean(project: Path) -> Iterator[Path]:
    """Each case starts from the committed project and leaves no process or file behind."""
    yield project
    assert untracked(project) == []
    # A killed process can take a moment to disappear from the process table.
    deadline = time.monotonic() + 10
    while (left := leftovers(project)) and time.monotonic() < deadline:
        time.sleep(0.5)
    assert left == []
    port = backend_port(project)
    assert port is not None, "the backend never started"
    assert not listening(port), f"port {port} is still bound"
    assert run(["git", "checkout", "--", "."], project).returncode == 0


def untracked(project: Path) -> list[str]:
    status = run(["git", "status", "--porcelain", "--untracked-files=all"], project).stdout
    return [line for line in status.splitlines() if line.startswith("??")]


def backend_port(project: Path) -> int | None:
    log = project / ".smoke" / "backend.log"
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    found = re.search(r"Uvicorn running on http://127\.0\.0\.1:(\d+)", text)
    return int(found.group(1)) if found else None


def listening(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def leftovers(project: Path) -> list[str]:
    """Command lines of running processes the recipe could have started: the API (its
    venv lives in the project), the smoke script and Playwright's Chromium."""
    if sys.platform == "win32":
        argv = [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            "Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }",
        ]
    else:
        argv = ["ps", "-eo", "args"]
    lines = run(argv, project, timeout=60).stdout.splitlines()
    marks = [str(project).replace("\\", "/").lower(), "scripts/smoke.js", "ms-playwright"]
    return [
        line for line in lines if any(mark in line.replace("\\", "/").lower() for mark in marks)
    ]


def smoke(project: Path, timeout: float = 300) -> subprocess.CompletedProcess[str]:
    return run(["just", "smoke"], project, timeout)


def edit(project: Path, name: str, old: str, new: str) -> None:
    path = project / name
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_the_contract_check_runs_smoke_and_passes(tmp_path: Path) -> None:
    result = check_template(TEMPLATE, log_dir=tmp_path)
    smoke_result = next(r for r in result.run.results if r.name == "smoke")
    assert smoke_result.status is GateStatus.PASSED, smoke_result.excerpt
    assert result.passed, (result.problems, result.notes)


@pytest.mark.skipif(sys.platform != "linux", reason="bubblewrap exists only on Linux")
def test_a_generated_project_passes_every_gate_in_the_sandbox(tmp_path: Path) -> None:
    """Install, lint, test and smoke with real Chromium, in an empty gate cache (T118)."""
    path = tmp_path / "demo"
    with open_template(TEMPLATE, None) as template:
        render(template, path, "demo")
        commands = load_contract(template.root, template.label).commands.gates()
    init_repo(path, "main", None)
    cache = tmp_path / "gate-cache"
    sandbox = Bubblewrap(tmp_path / "home", cache)
    gates = run_gates(path, commands, DEFAULT_TIMEOUTS, tmp_path / "logs", sandbox=sandbox)
    assert gates.passed, gates.first_failure
    ran = {r.name for r in gates.results if r.status is GateStatus.PASSED}
    assert ran >= {"install", "lint", "test", "smoke"}
    assert list((cache / "cache" / "ms-playwright").glob("chromium*"))


def test_a_fresh_project_passes(clean: Path) -> None:
    result = smoke(clean)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "smoke: passed" in result.stdout


def test_a_500_from_a_read_endpoint_fails_naming_it(clean: Path) -> None:
    edit(
        clean,
        ITEMS_ROUTER,
        "    return [ItemRead.model_validate(item) for item in items.list_items(session)]",
        "    raise HTTPException(status_code=500, detail='broken on purpose')",
    )
    result = smoke(clean)
    assert result.returncode != 0
    assert "step:   list items" in result.stderr
    assert re.search(r"target: http://127\.0\.0\.1:\d+/api/items\n", result.stderr)
    assert "HTTP 500" in result.stderr


def test_an_empty_render_fails_with_a_screenshot(clean: Path) -> None:
    edit(clean, APP, "return <HomePage />;", "return <main />;")
    result = smoke(clean)
    assert result.returncode != 0
    assert "never showed" in result.stderr
    screenshot = Path(".smoke") / "failure.png"
    assert f"screenshot: {screenshot}" in result.stderr
    assert (clean / screenshot).is_file()


def test_a_component_that_throws_on_mount_fails_quoting_it(clean: Path) -> None:
    edit(
        clean,
        APP,
        "export function App() {\n",
        "let thrown = false;\n\nexport function App() {\n"
        '  if (!thrown) {\n    thrown = true;\n    throw new Error("boom on mount");\n  }\n',
    )
    result = smoke(clean)
    assert result.returncode != 0
    assert "first browser error: console.error: caused by: boom on mount" in result.stderr


def test_a_console_error_fails_quoting_it(clean: Path) -> None:
    edit(
        clean,
        APP,
        "export function App() {\n",
        'export function App() {\n  console.error("deliberate smoke error");\n',
    )
    result = smoke(clean)
    assert result.returncode != 0
    assert "the page logged an error" in result.stderr
    assert "first browser error: console.error: deliberate smoke error" in result.stderr


def test_a_backend_that_never_answers_times_out(clean: Path) -> None:
    edit(clean, HEALTH_ROUTER, '    return Health(status="ok")', "    raise RuntimeError")
    result = smoke(clean)
    assert result.returncode != 0
    assert "step:   wait for the backend" in result.stderr
    assert "no answer within 60 s" in result.stderr


def test_the_gate_s_timeout_leaves_nothing_running(clean: Path) -> None:
    # The backend never answers, so the gate's limit stops the recipe mid-wait.
    edit(clean, HEALTH_ROUTER, '    return Health(status="ok")', "    raise RuntimeError")
    result = try_command("smoke", "just smoke", clean, 20, sandbox=UNSANDBOXED)
    assert result.status is GateStatus.TIMED_OUT

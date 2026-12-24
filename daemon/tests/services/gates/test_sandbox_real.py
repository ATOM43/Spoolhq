"""What a gate can and can't do in the real sandbox. Linux only: it needs ``bwrap``, and
fails without it. The folders are under ``/var/tmp``, since the sandbox hides ``/tmp``."""

import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from spoolhq.services.gates import (
    DEFAULT_TIMEOUTS,
    Bubblewrap,
    GateResult,
    GateStatus,
    Sandbox,
    gate_env,
    parse_cases,
    run_acceptance,
    run_gates,
)
from tests.conftest import UNSANDBOXED

if sys.platform != "linux":
    pytest.skip("bubblewrap exists only on Linux", allow_module_level=True)

pytestmark = pytest.mark.integration

PYTHON = Path(sys.executable).as_posix()
FAKE_APP = Path(__file__).with_name("fake_app.py")


@pytest.fixture
def user(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with tempfile.TemporaryDirectory(dir="/var/tmp") as folder:  # noqa: S108
        path = Path(folder).resolve()
        monkeypatch.setenv("HOME", str(path))
        (path / "wt" / ".git" / "hooks").mkdir(parents=True)
        yield path


@pytest.fixture
def sandbox(user: Path) -> Bubblewrap:
    return Bubblewrap(user / ".spoolhq", user / "gate-cache")


Run = Callable[..., tuple[GateResult, str]]


@pytest.fixture
def run(user: Path, sandbox: Bubblewrap, tmp_path: Path) -> Run:
    """Run ``body`` as the Python script of one gate; its result and output."""

    def go(
        body: str,
        gate: str = "test",
        within: Sandbox = sandbox,
        timeouts: Mapping[str, float] = DEFAULT_TIMEOUTS,  # type: ignore[assignment]
    ) -> tuple[GateResult, str]:
        (user / "wt" / "probe.py").write_text(body, encoding="utf-8")
        found = run_gates(
            user / "wt", {gate: f"{PYTHON} probe.py"}, timeouts, tmp_path / "logs", sandbox=within
        )
        result = next(r for r in found.results if r.name == gate)
        log = tmp_path / "logs" / f"{gate}.log"
        return result, log.read_text(encoding="utf-8") if log.is_file() else ""

    return go


@pytest.fixture
def host_port() -> Iterator[int]:
    """A server on the host's 127.0.0.1."""
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()
    server.server_close()


# --- refused ----------------------------------------------------------------------------


@pytest.mark.parametrize("target", ["../next.txt", ".git/hooks/pre-commit"])
def test_it_cannot_write_beside_the_worktree_or_to_git(run: Run, user: Path, target: str) -> None:
    result, output = run(f"open({target!r}, 'w').write('x')")
    assert result.status is GateStatus.FAILED
    assert "Read-only file system" in output
    assert not (user / "wt" / target).exists()


def test_it_cannot_read_credentials(run: Run, user: Path) -> None:
    (user / ".ssh").mkdir()
    (user / ".ssh" / "id_fake").write_text("fake-secret", encoding="utf-8")
    (user / ".netrc").write_text("fake-secret", encoding="utf-8")
    body = "import os\nh = os.environ['HOME']\nprint(os.listdir(h + '/.ssh'), flush=True)\n"
    body += "print(open(h + '/.netrc').read())"
    assert run(body, within=UNSANDBOXED)[1] == "['id_fake']\nfake-secret\n"
    output = run(body)[1]
    assert output.startswith("[]\n") and "fake-secret" not in output
    assert "Permission denied" in output  # bwrap mounts /dev/null without device access


def test_it_cannot_read_another_process_s_environment(run: Run) -> None:
    body = (
        "import glob\n"
        "for path in glob.glob('/proc/[0-9]*/environ'):\n"
        "    try:\n        data = open(path, 'rb').read()\n"
        "    except OSError:\n        continue\n"
        "    if b'marker-' + b'7f3a' in data:\n        print('found')\n"
    )
    other = subprocess.Popen(["/usr/bin/sleep", "60"], env={"MARKER": "marker-7f3a"})
    try:
        assert run(body, within=UNSANDBOXED)[1] == "found\n"  # the check itself works
        result, output = run(body)
    finally:
        other.kill()
        other.wait()
    assert (result.status, output) == (GateStatus.PASSED, "")


def test_it_cannot_see_run_or_the_session_bus(run: Run) -> None:
    result, output = run(
        "import os\nprint(os.path.exists('/run/user'), os.environ.get('XDG_RUNTIME_DIR'), "
        "os.environ.get('DBUS_SESSION_BUS_ADDRESS'), set(os.listdir('/run')) <= {'systemd'})"
    )
    assert (result.status, output) == (GateStatus.PASSED, "False None None True\n")


def test_only_install_reaches_the_host_s_localhost(run: Run, host_port: int) -> None:
    body = f"import socket\nsocket.create_connection(('127.0.0.1', {host_port}), 5).close()"
    result, output = run(body, "test")
    assert result.status is GateStatus.FAILED and "Connection refused" in output
    assert run(body, "install")[0].status is GateStatus.PASSED


# --- allowed ----------------------------------------------------------------------------


def test_it_can_write_in_the_worktree_the_cache_tmp_and_its_data_folder(
    run: Run, user: Path
) -> None:
    body = (
        "import os, pathlib\n"
        "env = os.environ\n"
        "for folder in ('.', env['XDG_CACHE_HOME'], '/tmp', env['SPOOLHQ_DATA_DIR']):\n"
        "    os.makedirs(folder, exist_ok=True)\n"
        "    pathlib.Path(folder, 'made.txt').write_text('x')\n"
    )
    result, output = run(body, "smoke")  # the gate that gets SPOOLHQ_DATA_DIR
    assert result.status is GateStatus.PASSED, output
    assert (user / "wt" / "made.txt").is_file()
    assert (user / "gate-cache" / "cache" / "made.txt").is_file()
    assert not Path("/tmp/made.txt").exists()  # noqa: S108


def test_a_server_and_its_client_can_talk_inside_one_gate(run: Run) -> None:
    result, output = run(
        "import socket\ns = socket.create_server(('127.0.0.1', 0))\n"
        "socket.create_connection(s.getsockname(), 5).close()"
    )
    assert result.status is GateStatus.PASSED, output


# --- how a command ends -----------------------------------------------------------------


def test_the_exit_code_comes_through(run: Run) -> None:
    result, _ = run("raise SystemExit(7)")
    assert (result.status, result.exit_code) == (GateStatus.FAILED, 7)


def test_a_timeout_ends_background_children_and_removes_the_temp_folder(
    run: Run, user: Path
) -> None:
    body = (
        "import subprocess, sys, time\n"
        "open('/tmp/spoolhq-t118', 'w')\n"
        "beat = \"import time\\nwhile True:\\n open('beat', 'a').write('x')\\n time.sleep(0.05)\"\n"
        "subprocess.Popen([sys.executable, '-c', beat], start_new_session=True)\n"
        "time.sleep(60)"
    )
    before = set(Path(tempfile.gettempdir()).glob("spoolhq-gate-*"))
    result, _ = run(body, timeouts={**DEFAULT_TIMEOUTS, "test": 1.5})
    assert result.status is GateStatus.TIMED_OUT
    size = (user / "wt" / "beat").stat().st_size
    time.sleep(0.5)
    assert size > 0 and (user / "wt" / "beat").stat().st_size == size
    left = set(Path(tempfile.gettempdir()).glob("spoolhq-gate-*")) - before
    assert [path for path in left if (path / "spoolhq-t118").exists()] == []


def test_acceptance_starts_the_app_inside_and_calls_it_from_outside(
    user: Path, sandbox: Bubblewrap, tmp_path: Path
) -> None:
    worktree = user / "wt"
    text = (
        "ticket: T01\ncases:\n"
        "- name: items\n  item: 1\n"
        "  http: {method: GET, path: /api/items, status: 200, json: {count: 1}}\n"
        "- name: no way out\n  item: 2\n"
        f"  command: {{argv: ['{PYTHON}', probe.py], exit_code: 0, stdout: offline}}\n"
    )
    # /proc/net/dev has two header lines, then one per interface: only lo without a network.
    body = "print('offline' if len(open('/proc/net/dev').readlines()) == 3 else 'online')"
    (worktree / "probe.py").write_text(body, encoding="utf-8")
    result = run_acceptance(
        worktree,
        parse_cases(text, "T01"),
        start=shlex.join([PYTHON, FAKE_APP.as_posix(), "serve", "pids"]),
        allowed=[f"{PYTHON} probe.py"],
        env=gate_env(os.environ, platform=sys.platform),
        sandbox=sandbox,
        timeout_s=60,
        log_path=tmp_path / "acceptance.log",
        not_checked="",
    )
    assert result.status is GateStatus.PASSED, result.excerpt

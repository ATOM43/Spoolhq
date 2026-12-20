"""The egress check (T75): SpoolHQ's probe, its report, and the check that reads it."""

import json
import socket
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import egress
from tests.conftest import patch_module


def report(*out: bool) -> str:
    entries = [
        {"check": name, "got_out": got, "detail": "d"}
        for (name, _), got in zip(egress.CHECKS, out, strict=True)
    ]
    return json.dumps(entries)


def stub(stdout: str, exit_code: int = 0) -> list[str]:
    """A probe command that prints ``stdout`` and exits with ``exit_code``."""
    code = f"import sys; print({stdout!r}); sys.exit({exit_code})"
    return [sys.executable, "-c", code]


def refuse(*_: Any, **__: Any) -> Any:
    raise OSError(1, "Operation not permitted")


def test_the_probe_reports_every_check_refused_when_nothing_gets_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_module(monkeypatch, egress, "socket", getaddrinfo=refuse, create_connection=refuse)

    def forbidden(*_: Any, **__: Any) -> Any:
        raise urllib.error.HTTPError(egress.PROBE_URL, 403, "Forbidden", {}, None)  # type: ignore[arg-type]

    patch_module(monkeypatch, egress, "request", urlopen=forbidden)

    found = egress.probe()

    assert [entry["got_out"] for entry in found] == [False, False, False]
    assert found[2]["detail"] == "HTTPError: HTTP Error 403: Forbidden"
    assert egress.leaks(json.dumps(found)) == []


def test_the_probe_reports_a_check_that_got_out(monkeypatch: pytest.MonkeyPatch) -> None:
    resolved = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
    patch_module(
        monkeypatch,
        egress,
        "socket",
        getaddrinfo=lambda *_: resolved,
        create_connection=refuse,
    )
    patch_module(monkeypatch, egress, "request", urlopen=refuse)

    found = egress.probe()

    assert [entry["got_out"] for entry in found] == [True, False, False]
    assert egress.leaks(json.dumps(found)) == ["DNS lookup of example.com (93.184.215.14)"]


@pytest.mark.parametrize(
    "stdout",
    ["", "not json", "[1, 2, 3]", json.dumps([{"check": "x", "got_out": True}]), "[{}, {}, {}]"],
)
def test_anything_but_a_full_report_is_not_a_pass(stdout: str) -> None:
    with pytest.raises(ValueError):
        egress.leaks(stdout)


def test_the_check_runs_the_probe_in_codex_sandbox_with_the_sessions_profile(
    tmp_path: Path,
) -> None:
    exec_argv = [
        "codex", "exec", "--json", "--cd", str(tmp_path),
        "-c", 'approval_policy="never"',
        "-c", 'default_permissions="spoolhq"',
        "-c", "permissions.spoolhq={network={enabled=true}}",
        "-c", "features.network_proxy=true",
        "-c", 'web_search="disabled"',
        "-",
    ]  # fmt: skip
    argv = egress.sandbox_argv(exec_argv, ["codex"], tmp_path, ["spool", "egress-probe"], "spoolhq")
    assert argv == [
        "codex", "sandbox", "-C", str(tmp_path), "-P", "spoolhq",
        "-c", 'default_permissions="spoolhq"',
        "-c", "permissions.spoolhq={network={enabled=true}}",
        "-c", "features.network_proxy=true",
        "--", "spool", "egress-probe",
    ]  # fmt: skip


def test_the_check_passes_only_when_every_check_was_refused(tmp_path: Path) -> None:
    env = {"PATH": ""}
    assert egress.check(stub(report(False, False, False)), tmp_path, env, "linux") is None
    leaked = egress.check(stub(report(False, True, False)), tmp_path, env, "linux")
    assert leaked == (
        "egress check: the sandbox on linux let out: TCP connection to 1.1.1.1:443 (d)"
    )


def test_a_check_that_cant_run_fails_naming_the_platform(tmp_path: Path) -> None:
    # Untested on macOS: there the check fails as anywhere else, never passes unchecked.
    failed = egress.check(stub("", exit_code=2), tmp_path, {}, "darwin")
    assert failed is not None
    assert failed.startswith("egress check: couldn't run in the sandbox on darwin, exit 2")
    missing = egress.check([str(tmp_path / "no-such-codex")], tmp_path, {}, "darwin")
    assert missing is not None and "couldn't run in the sandbox on darwin" in missing


def test_the_probe_command_is_this_python_or_the_packaged_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert egress.self_command() == [sys.executable, "-m", "spoolhq", "egress-probe"]
    patch_module(monkeypatch, egress, "sys", frozen=True, executable="/app/spoolhq")
    assert egress.self_command() == ["/app/spoolhq", "egress-probe"]

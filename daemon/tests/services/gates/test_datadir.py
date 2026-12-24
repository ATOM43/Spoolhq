"""T96: every gate that starts the app gets its own new, empty ``SPOOLHQ_DATA_DIR``,
outside the worktree and removed afterwards; an app that ignores it is never a pass."""

import os
import shlex
import sys
from pathlib import Path

import pytest

from spoolhq.services.gates import (
    DEFAULT_TIMEOUTS,
    GateStatus,
    acceptance,
    check_start,
    gate_env,
    run_gates,
)
from spoolhq.services.gates.cases import parse_cases
from spoolhq.services.gates.datadir import DATA_DIR_VAR
from tests.conftest import UNSANDBOXED, fake_tool_cmd, run_git
from tests.services.gates.test_acceptance import ITEMS_WRONG, T11, app, cases, run

pytestmark = pytest.mark.integration

PYTHON = Path(sys.executable).as_posix()
# Writes the SPOOLHQ_DATA_DIR it got, and whether it was empty, to argv[1]; with a port
# after that it keeps running (a `start` command), otherwise it exits 0 (a smoke command).
RECORDER = """\
import os, pathlib, sys, time
folder = os.environ.get("SPOOLHQ_DATA_DIR", "")
empty = bool(folder) and not any(pathlib.Path(folder).iterdir())
pathlib.Path(sys.argv[1]).write_text(f"{folder}\\n{empty}", encoding="utf-8")
if len(sys.argv) > 2:
    time.sleep(60)
"""


def worktree(tmp_path: Path) -> Path:
    folder = tmp_path / "wt"
    folder.mkdir(exist_ok=True)
    return folder


def recorder(tmp_path: Path, out: Path) -> str:
    script = tmp_path / "recorder.py"
    script.write_text(RECORDER, encoding="utf-8")
    return shlex.join([PYTHON, script.as_posix(), out.as_posix()])


def recorded(out: Path) -> tuple[Path, bool]:
    folder, empty = out.read_text(encoding="utf-8").split("\n")
    return Path(folder), empty == "True"


def data_dir_of(pid_file: Path) -> Path:
    """The ``SPOOLHQ_DATA_DIR`` the fake app's server was started with."""
    return Path(Path(f"{pid_file}.datadir").read_text(encoding="utf-8"))


def outside(folder: Path, tree: Path) -> bool:
    return not folder.resolve().is_relative_to(tree.resolve())


def test_a_gate_run_passes_a_new_directory_outside_the_worktree_and_removes_it(
    tmp_path: Path,
) -> None:
    wt, pid_file = worktree(tmp_path), tmp_path / "pids"
    result = run(wt, parse_cases(T11, "T11"), start=app("serve", pid_file))
    data = data_dir_of(pid_file)
    assert result.status is GateStatus.PASSED, result.excerpt
    assert data.name.startswith("spoolhq-data-") and outside(data, wt)
    assert not data.exists()
    log = (wt / "logs" / "acceptance.log").read_text(encoding="utf-8")
    assert log.startswith(f"data directory: {DATA_DIR_VAR}={data} (new and empty at the start)")


def test_the_directory_is_removed_when_the_gate_fails_and_its_output_names_it(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "pids"
    result = run(worktree(tmp_path), cases(ITEMS_WRONG), start=app("serve", pid_file))
    data = data_dir_of(pid_file)
    assert result.status is GateStatus.FAILED
    assert f"data directory: {DATA_DIR_VAR}={data} (new and empty at the start)" in result.excerpt
    assert not data.exists()


def test_the_directory_is_removed_when_the_run_is_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Path] = []

    def cancelled(*args: object, **_: object) -> None:
        env = args[2]
        assert isinstance(env, dict)
        seen.append(Path(env[DATA_DIR_VAR]))
        assert seen[0].is_dir()
        raise KeyboardInterrupt

    monkeypatch.setattr(acceptance, "_run_http", cancelled)
    with pytest.raises(KeyboardInterrupt):
        run(worktree(tmp_path), cases(ITEMS_WRONG), start="unused")
    assert seen and not seen[0].exists()


def test_t11s_counting_case_gives_the_same_result_on_every_run(tmp_path: Path) -> None:
    """The regression test for T96: T11's worktree kept its `backend/app.db` between gate
    runs, so its `?status=Open` case saw 3 demands on the first run and 63 by the tenth."""
    wt, open_case = worktree(tmp_path), parse_cases(T11, "T11")[:1]
    first = run(wt, open_case, start=app("serve", tmp_path / "pids-1"))
    second = run(wt, open_case, start=app("serve", tmp_path / "pids-2"))
    assert (first.status, second.status) == (GateStatus.PASSED, GateStatus.PASSED), second.excerpt
    assert data_dir_of(tmp_path / "pids-1") != data_dir_of(tmp_path / "pids-2")


def test_an_app_that_ignores_the_directory_is_not_checked_never_passed(tmp_path: Path) -> None:
    result = run(worktree(tmp_path), parse_cases(T11, "T11"), start=app("ignore", tmp_path / "p"))
    assert result.status is GateStatus.NOT_CHECKED
    first = result.excerpt.splitlines()[0]
    assert first.startswith(
        f"not checked: the project does not keep its state under {DATA_DIR_VAR}"
    )
    assert "`POST /api/demands` succeeded" in first


def test_before_steps_that_are_all_gets_do_not_trigger_the_check(tmp_path: Path) -> None:
    reads = """\
- name: items after a read
  item: 1
  http:
    method: GET
    path: /api/items
    before: [{method: GET, path: /api/items}]
    status: 200
"""
    result = run(worktree(tmp_path), cases(reads), start=app("ignore", tmp_path / "pids"))
    assert result.status is GateStatus.PASSED, result.excerpt


def test_the_gate_writes_nothing_into_the_worktree(tmp_path: Path) -> None:
    wt = worktree(tmp_path)
    run_git(wt, "init", "--quiet")
    result = acceptance.run_acceptance(
        wt,
        parse_cases(T11, "T11"),
        start=app("serve", tmp_path / "pids"),
        allowed=(),
        env=gate_env(os.environ, platform=sys.platform),
        timeout_s=60,
        log_path=tmp_path / "logs" / "acceptance.log",
        not_checked="",
        sandbox=UNSANDBOXED,
    )
    assert result.status is GateStatus.PASSED, result.excerpt
    assert run_git(wt, "status", "--porcelain", "--ignored") == ""


def test_smoke_and_acceptance_each_get_their_own_directory(tmp_path: Path) -> None:
    wt, out, pid_file = worktree(tmp_path), tmp_path / "smoke-dir", tmp_path / "pids"
    pass_ = fake_tool_cmd("pass")
    commands = {"install": pass_, "lint": pass_, "test": pass_, "smoke": recorder(tmp_path, out)}
    gates = run_gates(wt, commands, DEFAULT_TIMEOUTS, tmp_path / "logs", sandbox=UNSANDBOXED)
    run(wt, parse_cases(T11, "T11"), start=app("serve", pid_file))
    smoke_dir, was_empty = recorded(out)
    assert gates.passed
    assert was_empty and outside(smoke_dir, wt) and not smoke_dir.exists()
    assert smoke_dir != data_dir_of(pid_file)
    log = (tmp_path / "logs" / "smoke.log").read_text(encoding="utf-8")
    assert f"{DATA_DIR_VAR}={smoke_dir}" in log


def test_a_failing_smoke_gate_names_its_directory_in_the_excerpt(tmp_path: Path) -> None:
    fail = fake_tool_cmd("fail")
    commands = {"install": fake_tool_cmd("pass"), "smoke": fail}
    gates = run_gates(
        worktree(tmp_path), commands, DEFAULT_TIMEOUTS, tmp_path / "logs", sandbox=UNSANDBOXED
    )
    smoke = next(result for result in gates.results if result.name == "smoke")
    assert smoke.status is GateStatus.FAILED
    assert smoke.excerpt.startswith(f"data directory: {DATA_DIR_VAR}=")


def test_check_start_gives_the_app_an_empty_directory_and_removes_it(tmp_path: Path) -> None:
    out = tmp_path / "start-dir"
    assert (
        check_start(recorder(tmp_path, out), worktree(tmp_path), 1.0, sandbox=UNSANDBOXED) is None
    )
    folder, was_empty = recorded(out)
    assert was_empty and not folder.exists()

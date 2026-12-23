"""services/templates/check.py: generate a template into a temp folder and run its gates."""

import functools
import re
import tempfile
import time
from pathlib import Path

import pytest

from spoolhq.services.gates import GateStatus
from spoolhq.services.notes import END, START
from spoolhq.services.templates import TemplateError, check_template
from spoolhq.services.templates import check as check_module
from tests.conftest import fake_tool_cmd, fixture_contract, make_template, patch_module
from tests.services.gates.test_process import alive

pytestmark = pytest.mark.integration  # the gates start subprocesses


def test_a_passing_template(tmp_path: Path) -> None:
    template = make_template(tmp_path / "tpl")
    seen = []
    result = check_template(str(template), log_dir=tmp_path / "logs", on_resolved=seen.append)
    assert result.run.passed
    assert [r.name for r in result.run.results] == ["install", "format", "lint", "test", "smoke"]
    assert result.contract.name == "fixture"
    assert [t.label for t in seen] == ["tpl"]
    assert (tmp_path / "logs" / "test.log").is_file()


def test_the_gates_run_in_a_git_work_tree(tmp_path: Path) -> None:
    # git exits 128 outside a work tree; the temp folder is not inside one.
    contract = fixture_contract(lint="git rev-parse --is-inside-work-tree")
    template = make_template(tmp_path / "tpl", contract=contract)
    result = check_template(str(template), log_dir=tmp_path / "logs")
    assert result.run.passed, result.run.results[2].excerpt


def test_a_failing_gate(tmp_path: Path) -> None:
    contract = fixture_contract(test=fake_tool_cmd("fail-test"))
    template = make_template(tmp_path / "tpl", contract=contract)
    result = check_template(str(template), log_dir=tmp_path / "logs")
    assert not result.run.passed
    assert result.run.results[3].status is GateStatus.FAILED


def test_an_invalid_contract_runs_nothing(tmp_path: Path) -> None:
    template = make_template(tmp_path / "x", contract=fixture_contract(install=None))
    with pytest.raises(TemplateError, match="has no 'install' command"):
        check_template(str(template), log_dir=tmp_path / "logs")
    assert not (tmp_path / "logs").exists()


def test_notes_files_that_dont_match_fail_the_check(tmp_path: Path) -> None:
    files = {
        "PROGRESS.md": f"# Progress\n\n{START}\n{END}\n",
        "DECISIONS.md": "# Decisions\n\n001 · Gone · docs/decisions/general.md\n",
    }
    template = make_template(tmp_path / "tpl", files=files)
    result = check_template(str(template), log_dir=tmp_path / "logs")
    assert result.run.passed
    assert result.notes == ("DECISIONS.md: 1 has no entry in docs/decisions/",)
    assert not result.passed


def no_check_folders(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    temp = tmp_path / "tmp"
    temp.mkdir()
    # The check's own work folder; the real tempfile.tempdir stays shared and untouched.
    mkdtemp = functools.partial(tempfile.mkdtemp, dir=temp)
    patch_module(monkeypatch, check_module, "tempfile", mkdtemp=mkdtemp)
    return temp


def test_declared_format_smoke_and_start_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temp = no_check_folders(monkeypatch, tmp_path)
    pids = tmp_path / "start.pid"
    contract = fixture_contract(
        format=fake_tool_cmd("pass"),
        smoke=fake_tool_cmd("pass"),
        start=fake_tool_cmd("sleep-with-child", pids.as_posix()),
    )
    template = make_template(tmp_path / "tpl", contract=contract)
    result = check_template(str(template), log_dir=tmp_path / "logs")
    assert result.passed, result.problems
    assert result.run.results[4].status is GateStatus.PASSED
    # start kept running and its process group was stopped afterwards.
    child = int(pids.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 5
    while alive(child) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not alive(child)
    assert list(temp.iterdir()) == []


def test_a_failing_smoke_rejects_the_template_and_leaves_no_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temp = no_check_folders(monkeypatch, tmp_path)
    contract = fixture_contract(smoke=fake_tool_cmd("fail-test"))
    template = make_template(tmp_path / "tpl", contract=contract)
    result = check_template(str(template), log_dir=tmp_path / "logs")
    assert not result.passed
    smoke = result.run.results[4]
    assert (smoke.name, smoke.status) == ("smoke", GateStatus.FAILED)
    assert list(temp.iterdir()) == []


def test_a_start_that_exits_rejects_the_template(tmp_path: Path) -> None:
    contract = fixture_contract(start=fake_tool_cmd("exit-soon"))
    template = make_template(tmp_path / "tpl", contract=contract)
    result = check_template(str(template), log_dir=tmp_path / "logs")
    assert result.run.passed
    assert not result.passed
    (problem,) = result.problems
    assert re.fullmatch(
        r"template 'fixture': commands\.start exited after \d+\.\ds; it must keep running",
        problem,
    )


def test_a_failing_format_rejects_the_template(tmp_path: Path) -> None:
    command = fake_tool_cmd("lint-error")
    template = make_template(tmp_path / "tpl", contract=fixture_contract(format=command))
    result = check_template(str(template), log_dir=tmp_path / "logs")
    assert not result.passed
    (problem,) = result.problems
    assert problem.startswith(f"template 'fixture': commands.format `{command}` exited 1\n")
    assert "Name 'x' is not defined" in problem


def test_a_failing_format_check_rejects_the_template(tmp_path: Path) -> None:
    command = fake_tool_cmd("lint-error")
    contract = fixture_contract(format=fake_tool_cmd("pass"), format_check=command)
    template = make_template(tmp_path / "tpl", contract=contract)
    result = check_template(str(template), log_dir=tmp_path / "logs")
    (problem,) = result.problems
    assert problem.startswith(f"template 'fixture': commands.format_check `{command}` exited 1\n")


def test_no_optional_commands_still_passes(tmp_path: Path) -> None:
    result = check_template(str(make_template(tmp_path / "tpl")), log_dir=tmp_path / "logs")
    assert result.passed
    assert result.problems == ()
    assert result.run.results[4].status is GateStatus.NOT_CHECKED

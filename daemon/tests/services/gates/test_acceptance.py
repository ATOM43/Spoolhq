"""The acceptance gate's runner: both case kinds, the app it starts and what it leaves."""

import json
import os
import shlex
import socket
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from spoolhq.services.gates import GateResult, GateStatus, acceptance, gate_env
from spoolhq.services.gates.acceptance import command_refusal, run_acceptance
from spoolhq.services.gates.cases import Case, parse_cases
from spoolhq.services.gates.matching import fill, subset_mismatch
from spoolhq.services.gates.runner import free_port
from tests.conftest import FIXTURES_DIR, UNSANDBOXED
from tests.services.gates.test_process import alive

pytestmark = pytest.mark.integration

FAKE_APP = Path(__file__).with_name("fake_app.py")
PYTHON = Path(sys.executable).as_posix()


def app(mode: str, pid_file: Path) -> str:
    return shlex.join([PYTHON, FAKE_APP.as_posix(), mode, pid_file.as_posix()])


def cases(text: str) -> tuple[Case, ...]:
    return parse_cases(f"ticket: T01\ncases:\n{text}", "T01")


ITEMS_OK = """\
- name: items list rev1
  item: 1
  http:
    method: GET
    path: /api/items
    status: 200
    json: {count: 1, items: [{id: 1, name: rev1, mass_kg: 2.5}]}
"""
ITEMS_WRONG = """\
- name: items count is 2
  item: 1
  http: {method: GET, path: /api/items, status: 200, json: {count: 2}}
"""
ECHO = """\
- name: echo
  item: 2
  http: {method: POST, path: /api/echo, body: {name: rev2}, status: 201, json: {name: rev2}}
"""
SLOW = """\
- name: slow
  item: 1
  http: {method: GET, path: /slow, status: 200}
"""


def run(
    tmp_path: Path,
    found: Sequence[Case],
    *,
    start: str | None = None,
    allowed: Sequence[str] = (),
    timeout_s: float = 60,
    log: str = "acceptance.log",
    not_checked: str = "",
) -> GateResult:
    return run_acceptance(
        tmp_path,
        found,
        start=start,
        allowed=allowed,
        env=gate_env(os.environ, platform=sys.platform),
        timeout_s=timeout_s,
        log_path=tmp_path / "logs" / log,
        not_checked=not_checked,
        sandbox=UNSANDBOXED,
    )


def cases_only(text: str) -> str:
    """A gate's excerpt or log without the line naming its data directory (``test_datadir``)."""
    return "\n".join(line for line in text.split("\n") if not line.startswith("data directory: "))


def pids(pid_file: Path) -> list[int]:
    return [int(line) for line in pid_file.read_text(encoding="utf-8").split()]


def gone(pid_file: Path, timeout_s: float = 10) -> bool:
    """Every process the fake app recorded has exited (a killed one may linger briefly)."""
    end = time.monotonic() + timeout_s
    while any(alive(pid) for pid in pids(pid_file)):
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)
    return True


@pytest.fixture
def port_8000() -> Iterator[None]:
    """Port 8000 held, as a developer's own server would: by this test when it is free,
    otherwise it is already held by someone else (another test worker), which is the
    same for the runner."""
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 8000))
            sock.listen()
        except OSError:
            pass
        yield


# --- matching, no processes --------------------------------------------------------------


def test_a_subset_matches_named_fields_and_ignores_the_rest() -> None:
    actual = {"a": {"b": 1, "c": [1, 2]}, "extra": True}
    assert subset_mismatch({"a": {"b": 1}}, actual) is None
    assert subset_mismatch({"a": {"c": [1, 2]}}, actual) is None
    assert subset_mismatch({"a": {"b": 2}}, actual) == "$.a.b: expected 2, got 1"
    assert subset_mismatch({"a": {"d": 1}}, actual) == "$.a.d: missing, expected 1"
    assert subset_mismatch({"a": {"c": [1]}}, actual) == "$.a.c: expected 1 items, got 2: [1, 2]"
    assert subset_mismatch({"extra": 1}, actual) == "$.extra: expected 1, got true"
    assert subset_mismatch({"a": 1}, [1]) == "$: expected an object, got [1]"


def test_fill_puts_an_earlier_steps_id_in_place() -> None:
    ids = {1: 7, 2: "a b"}
    assert fill({"id": "{{step1.id}}", "x": ["n{{step1.id}}"]}, ids) == {"id": 7, "x": ["n7"]}
    assert fill("/api/{{step2.id}}/{{step1.id}}", ids, in_path=True) == "/api/a%20b/7"
    assert fill(3, ids) == 3
    with pytest.raises(KeyError):
        fill("{{step3.id}}", ids)


def test_a_command_must_start_with_one_the_implementer_may_run() -> None:
    allowed = ["just test", "uv run spool"]
    assert command_refusal(["just", "test", "-k", "x"], allowed) is None
    assert command_refusal(["uv", "run", "spool", "list"], allowed) is None
    assert command_refusal(["just", "deploy"], allowed) == (
        "`just deploy` is not one of the project's commands (`just test`, `uv run spool`)"
    )
    assert command_refusal(["rm", "-rf", "/"], []) == (
        "`rm -rf /` is not one of the project's commands (none)"
    )


def test_no_cases_is_not_checked_and_never_a_pass(tmp_path: Path) -> None:
    result = run(tmp_path, (), not_checked="not checked: T01 has no acceptance cases")
    assert result.status is GateStatus.NOT_CHECKED
    assert result.status is not GateStatus.PASSED
    assert result.excerpt == "not checked: T01 has no acceptance cases"
    assert result.name == "acceptance"


# --- command cases -----------------------------------------------------------------------

COMMAND = shlex.join([PYTHON, "-c"])


def command_case(code: str, exit_code: int, stdout: str) -> tuple[Case, ...]:
    command = {"argv": [PYTHON, "-c", code], "exit_code": exit_code, "stdout": stdout}
    return cases(f"- name: cli\n  item: 3\n  command: {json.dumps(command)}\n")


def test_a_command_case_passes_on_its_exit_code_and_stdout(tmp_path: Path) -> None:
    found = command_case("print('rev1 2.5 kg')", 0, "rev1 2.5")
    result = run(tmp_path, found, allowed=[COMMAND])
    assert (result.status, result.excerpt) == (GateStatus.PASSED, "")
    log = (tmp_path / "logs" / "acceptance.log").read_text(encoding="utf-8")
    assert cases_only(log) == "✓ cli (Done when item 3)\n"


def test_a_command_case_fails_on_a_different_exit_code(tmp_path: Path) -> None:
    found = command_case("import sys; print('rev1'); sys.exit(3)", 0, "rev1")
    result = run(tmp_path, found, allowed=[COMMAND])
    assert result.status is GateStatus.FAILED
    assert (
        cases_only(result.excerpt)
        == "✗ cli (Done when item 3): exit code 3, expected 0; stdout 'rev1'"
    )


DECLINED = (
    "left to the reviewer: Done when item 1: it is a UI label\n"
    "left to the reviewer: Done when item 2: it names no interface"
)


def test_a_partly_checked_pass_says_what_it_did_not_check(tmp_path: Path) -> None:
    found = command_case("print('rev1')", 0, "rev1")
    result = run(tmp_path, found, allowed=[COMMAND], not_checked=DECLINED)
    assert (result.status, result.excerpt) == (GateStatus.PASSED, DECLINED)
    assert (
        result.command == "acceptance cases: 1 item with cases, 2 declined and left to the reviewer"
    )


def test_a_partly_checked_failure_lists_the_failure_then_what_it_did_not_check(
    tmp_path: Path,
) -> None:
    found = command_case("print('rev2')", 0, "rev1")
    one = DECLINED.splitlines()[0]
    result = run(tmp_path, found, allowed=[COMMAND], not_checked=one)
    assert result.status is GateStatus.FAILED
    assert cases_only(result.excerpt).splitlines() == [
        "✗ cli (Done when item 3): stdout doesn't contain 'rev1'; got 'rev2'",
        one,
    ]
    assert (
        result.command == "acceptance cases: 1 item with cases, 1 declined and left to the reviewer"
    )


def test_a_command_case_fails_when_stdout_lacks_the_match(tmp_path: Path) -> None:
    found = command_case("print('rev2')", 0, "rev1")
    result = run(tmp_path, found, allowed=[COMMAND])
    assert result.status is GateStatus.FAILED
    assert (
        cases_only(result.excerpt)
        == "✗ cli (Done when item 3): stdout doesn't contain 'rev1'; got 'rev2'"
    )


def test_a_command_outside_the_allowlist_never_runs(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    found = command_case(f"open({marker.as_posix()!r}, 'w')", 0, "x")
    result = run(tmp_path, found, allowed=["just test"])
    assert result.status is GateStatus.FAILED
    assert "is not one of the project's commands (`just test`)" in result.excerpt
    assert not marker.exists()


# --- HTTP cases and the app ----------------------------------------------------------------


def test_http_cases_pass_on_status_and_named_fields(tmp_path: Path) -> None:
    pid_file = tmp_path / "pids"
    result = run(tmp_path, cases(ITEMS_OK + ECHO), start=app("serve", pid_file))
    assert (result.status, result.excerpt) == (GateStatus.PASSED, "")
    assert gone(pid_file)


THING = """\
- name: a stored thing can be read back
  item: 1
  http:
    before:
    - {method: POST, path: /api/things, body: {name: rev2}}
    method: GET
    path: "/api/things/{{step1.id}}"
    status: 200
    json: {id: "{{step1.id}}", name: rev2}
"""


def test_a_multi_step_case_uses_an_earlier_steps_id(tmp_path: Path) -> None:
    pid_file = tmp_path / "pids"
    result = run(tmp_path, cases(THING), start=app("serve", pid_file))
    assert result.status is GateStatus.PASSED, result.excerpt


def test_a_failing_earlier_step_fails_the_case_and_names_the_step(tmp_path: Path) -> None:
    pid_file = tmp_path / "pids"
    broken = THING.replace("path: /api/things,", "path: /api/nothing,", 1)
    broken = broken.replace("method: POST", "method: GET", 1)
    result = run(tmp_path, cases(broken), start=app("serve", pid_file))
    assert result.status is GateStatus.FAILED
    assert "GET /api/nothing (step 1): status 404, so the steps after it can't run" in (
        result.excerpt
    )


def test_a_step_using_an_id_its_step_never_returned_fails(tmp_path: Path) -> None:
    pid_file = tmp_path / "pids"
    no_id = THING.replace("path: /api/things,", "path: /api/echo,", 1)
    result = run(tmp_path, cases(no_id), start=app("serve", pid_file))
    assert result.status is GateStatus.FAILED
    assert "(step 2): step 1's response had no id" in result.excerpt


def test_an_http_case_fails_when_one_named_field_differs(tmp_path: Path) -> None:
    pid_file = tmp_path / "pids"
    result = run(tmp_path, cases(ITEMS_OK + ITEMS_WRONG), start=app("serve", pid_file))
    assert result.status is GateStatus.FAILED
    assert cases_only(result.excerpt) == (
        "✗ items count is 2 (Done when item 1): GET /api/items: $.count: expected 2, got 1"
    )
    assert gone(pid_file)


def test_an_http_case_fails_on_a_different_status(tmp_path: Path) -> None:
    missing = "- name: gone\n  item: 1\n  http: {method: GET, path: /nope, status: 200}\n"
    result = run(tmp_path, cases(missing), start=app("serve", tmp_path / "pids"))
    assert (
        cases_only(result.excerpt)
        == "✗ gone (Done when item 1): GET /nope: status 404, expected 200"
    )


def test_http_cases_without_a_start_command_fail_and_say_so(tmp_path: Path) -> None:
    result = run(tmp_path, cases(ITEMS_OK))
    assert result.status is GateStatus.FAILED
    assert cases_only(result.excerpt) == (
        "✗ items list rev1 (Done when item 1): not run: no `start` command:"
        " declare commands.start or gates.acceptance.start"
    )


def test_the_runner_passes_a_free_port_and_concurrent_runs_do_not_collide(
    tmp_path: Path, port_8000: None
) -> None:
    results: dict[int, GateResult] = {}

    def one(index: int) -> None:
        folder = tmp_path / str(index)
        folder.mkdir()
        results[index] = run(folder, cases(ITEMS_OK), start=app("serve", folder / "pids"))

    threads = [threading.Thread(target=one, args=(index,)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [results[i].status for i in range(2)] == [GateStatus.PASSED, GateStatus.PASSED]
    for index in range(2):
        assert gone(tmp_path / str(index) / "pids")


@pytest.mark.parametrize(
    ("mode", "found", "timeout_s", "status"),
    [
        ("serve", ITEMS_OK, 60, GateStatus.PASSED),
        ("serve", ITEMS_WRONG, 60, GateStatus.FAILED),
        ("serve", SLOW, 4, GateStatus.FAILED),
        ("detach", ITEMS_OK, 60, GateStatus.PASSED),
        ("silent", ITEMS_OK, 3, GateStatus.FAILED),
    ],
    ids=["passed", "failed", "timed-out", "child-left-after-exit", "never-answers"],
)
def test_no_process_or_port_survives_a_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    found: str,
    timeout_s: float,
    status: GateStatus,
) -> None:
    pid_file = tmp_path / "pids"
    seen: list[int] = []
    real_free_port = free_port

    def spy(port: int = 0) -> int:
        bound = real_free_port(port)
        if port == 0:
            seen.append(bound)
        return bound

    monkeypatch.setattr(acceptance, "free_port", spy)
    result = run(tmp_path, cases(found), start=app(mode, pid_file), timeout_s=timeout_s)
    assert result.status is status, result.excerpt
    assert gone(pid_file)
    assert seen and seen[0] != 8000
    assert not acceptance._answers(seen[0])  # nothing listens on the port it bound
    if mode == "silent":
        assert "didn't accept connections" in result.excerpt
    if found == SLOW:
        assert result.excerpt.startswith("gate 'acceptance' timed out after its 4 s limit")


def test_a_declared_command_must_match_token_for_token() -> None:
    exact = [["uv", "run", "app", "import"]]
    assert command_refusal(["uv", "run", "app", "import"], [], exact) is None
    for argv in (["uv", "run", "app", "import", "x"], ["uv", "run", "app"], ["uv", "run", "rm"]):
        assert command_refusal(argv, [], exact) == (
            f"`{' '.join(argv)}` is not one of the project's commands (exactly `uv run app import`)"
        )


# --- the dogfood project's T11, against a stub whose rows carry ids and more --------------

T11 = (FIXTURES_DIR / "dogfood_cases" / "T11.yaml").read_text(encoding="utf-8")


def test_t11s_open_and_resolved_cases_pass_against_full_rows(tmp_path: Path) -> None:
    open_case, resolved_case = parse_cases(T11, "T11")
    assert open_case.http is not None and resolved_case.http is not None
    assert "status=Open" in open_case.http.path and "status=Resolved" in resolved_case.http.path
    pid_file = tmp_path / "pids"
    result = run(tmp_path, (open_case, resolved_case), start=app("serve", pid_file))
    assert (result.status, result.excerpt) == (GateStatus.PASSED, "")


def test_t11s_resolved_case_passes_on_an_empty_list(tmp_path: Path) -> None:
    resolved = parse_cases(T11, "T11")[1:]
    result = run(tmp_path, resolved, start=app("serve", tmp_path / "pids"))
    assert result.status is GateStatus.PASSED, result.excerpt


def test_a_genuinely_wrong_expectation_still_fails(tmp_path: Path) -> None:
    four = T11.replace("    - status: Open\n", "    - status: Open\n    - status: Open\n", 1)
    result = run(tmp_path, parse_cases(four, "T11")[:1], start=app("serve", tmp_path / "pids"))
    assert result.status is GateStatus.FAILED
    assert "(step 4): $: expected 4 items, got 3: [{" in result.excerpt

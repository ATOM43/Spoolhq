"""T177: no acceptance case sees what another one did. Each that writes has an app and a data
directory of its own, those that only read share one app, and nothing is left behind."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.gates import GateStatus, acceptance
from spoolhq.services.gates.cases import Case
from spoolhq.services.gates.datadir import DATA_DIR_VAR
from spoolhq.services.gates.runner import free_port
from tests.services.gates.test_acceptance import COMMAND, PYTHON, app, cases, gone, run
from tests.services.gates.test_process import alive

pytestmark = pytest.mark.integration


def http(name: str, **fields: Any) -> dict[str, Any]:
    return {"name": name, "item": 1, "http": {"path": "/api/things", "status": 200, **fields}}


def lends(book: str) -> dict[str, Any]:
    """Creates one loan and expects a list with exactly that one."""
    step = {"method": "POST", "path": "/api/things", "body": {"book": book}}
    return http(f"lends {book}", before=[step], method="GET", json=[{"book": book}])


EMPTY = http("no loans yet", method="GET", json=[])
ADD = http("adds a loan", method="POST", body={"book": "Dune"}, status=201)
REFUSED = http("refuses a loan", method="POST", path="/api/refused", body={}, status=422)
SLOW = http("slow", method="GET", path="/slow", before=[ADD["http"] | {"path": "/api/things"}])
del SLOW["http"]["before"][0]["status"]


def found(*rows: dict[str, Any]) -> tuple[Case, ...]:
    return cases(f" {json.dumps(list(rows))}")


def data_dirs(pid_file: Path) -> list[Path]:
    """The data directory of each start of the app, in order."""
    text = Path(f"{pid_file}.datadirs").read_text(encoding="utf-8")
    return [Path(line) for line in text.splitlines()]


@pytest.fixture
def ports(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Each port the gate starts the app on."""
    seen: list[int] = []

    def spy() -> int:
        seen.append(free_port())
        return seen[-1]

    monkeypatch.setattr(acceptance, "free_port", spy)
    return seen


def nothing_left(pid_file: Path, ports: Sequence[int]) -> bool:
    return (
        gone(pid_file)
        and not any(acceptance._answers(port) for port in ports)
        and not any(folder.exists() for folder in data_dirs(pid_file))
    )


LOANS = (lends("Dune"), lends("Emma"), lends("Ulysses"))


@pytest.mark.parametrize("rows", [LOANS, LOANS[::-1], (lends("Dune"), EMPTY)])
def test_each_case_sees_only_its_own_loans(
    tmp_path: Path, ports: list[int], rows: tuple[dict[str, Any], ...]
) -> None:
    pid_file = tmp_path / "pids"
    result = run(tmp_path, found(*rows), start=app("serve", pid_file))
    assert (result.status, result.excerpt) == (GateStatus.PASSED, "")
    assert len(set(data_dirs(pid_file))) == len(ports) == len(rows)
    assert nothing_left(pid_file, ports)
    log = (tmp_path / "logs" / "acceptance.log").read_text(encoding="utf-8")
    assert log.splitlines()[1:] == [f"✓ {row['name']} (Done when item 1)" for row in rows]
    started = (tmp_path / "logs" / "acceptance-start.log").read_text(encoding="utf-8")
    heads = [line for line in started.splitlines() if line.startswith("---")]
    assert heads == [f"--- app started for case: {row['name']}" for row in rows]


@pytest.mark.parametrize(
    ("rows", "starts"),
    [
        ((EMPTY, EMPTY, EMPTY), 1),
        ((EMPTY, ADD, EMPTY), 2),
        ((REFUSED, EMPTY), 2),
        ((EMPTY, ADD), 1),
    ],
    ids=["reads", "a-write-between", "a-refused-write", "a-write-after-a-read"],
)
def test_the_app_is_started_again_only_after_a_write(
    tmp_path: Path, ports: list[int], rows: tuple[dict[str, Any], ...], starts: int
) -> None:
    result = run(tmp_path, found(*rows), start=app("serve", tmp_path / "pids"))
    assert result.status is GateStatus.PASSED, result.excerpt
    assert len(ports) == starts


def test_a_command_case_does_not_see_the_file_of_the_one_before(tmp_path: Path) -> None:
    code = (
        f"import os, pathlib; d = pathlib.Path(os.environ[{DATA_DIR_VAR!r}]); "
        "print(len(list(d.iterdir())), 'files'); (d / 'loans').write_text('1')"
    )
    command = {"argv": [PYTHON, "-c", code], "stdout": "0 files"}
    rows = [{"name": name, "item": 1, "command": command} for name in ("one", "two")]
    result = run(tmp_path, found(*rows), allowed=[COMMAND])
    assert result.status is GateStatus.PASSED, result.excerpt


def test_an_app_that_cannot_start_again_is_not_started_a_third_time(
    tmp_path: Path, ports: list[int]
) -> None:
    pid_file = tmp_path / "pids"
    result = run(tmp_path, found(*LOANS, EMPTY), start=app("once", pid_file))
    assert result.status is GateStatus.FAILED
    lines = result.excerpt.splitlines()
    assert len(lines) == 4 and "lends Dune" not in result.excerpt  # the last names the data
    for name, line in zip(("lends Emma", "lends Ulysses", "no loans yet"), lines, strict=False):
        assert line.startswith(f"✗ {name} (Done when item 1): not run: `")
        assert line.endswith("exited with code 3 before answering")
    assert len(ports) == 2
    assert nothing_left(pid_file, ports)


def test_a_port_that_stays_held_ends_the_cases(
    tmp_path: Path, ports: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(acceptance, "_port_released", lambda _: False)
    result = run(tmp_path, found(*LOANS[:2]), start=app("serve", tmp_path / "pids"))
    held = f"port {ports[0]} was still held after the app was stopped"
    assert result.status is GateStatus.FAILED and len(ports) == 1
    assert result.excerpt.splitlines()[:2] == [
        f"✗ lends Emma (Done when item 1): not run: {held}",
        f"✗ {held}",
    ]


def test_a_timeout_in_the_second_case_leaves_nothing_and_says_what_the_starts_took(
    tmp_path: Path, ports: list[int]
) -> None:
    pid_file = tmp_path / "pids"
    rows = found(lends("Dune"), SLOW, EMPTY)
    result = run(tmp_path, rows, start=app("serve", pid_file), timeout_s=8)
    assert result.status is GateStatus.FAILED
    first, slow, last, _ = result.excerpt.splitlines()
    assert first.startswith(
        "gate 'acceptance' timed out after its 8 s limit; the app was started 2 times, which took "
    )
    assert "✗ slow" in slow
    assert last == "✗ no loans yet (Done when item 1): not run: the gate's time limit ran out"
    assert nothing_left(pid_file, ports)


def test_a_cancel_in_the_second_case_leaves_nothing(
    tmp_path: Path, ports: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file, request = tmp_path / "pids", acceptance._request

    def cancelled(*args: Any) -> str | None:
        if len(ports) == 2:
            raise KeyboardInterrupt
        return request(*args)

    monkeypatch.setattr(acceptance, "_request", cancelled)
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, found(*LOANS), start=app("serve", pid_file))
    assert len(ports) == 2 and nothing_left(pid_file, ports)


def test_a_cancelled_command_case_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[int] = []

    def cancel(**_: Any) -> tuple[Any, Any]:
        raise KeyboardInterrupt

    class Cancelled(acceptance.ProcessTree):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            started.append(self.proc.pid)
            self.proc.communicate = cancel  # type: ignore[method-assign]

    monkeypatch.setattr(acceptance, "ProcessTree", Cancelled)
    command = {"argv": [PYTHON, "-c", "import time; time.sleep(60)"], "stdout": "x"}
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, found({"name": "c", "item": 1, "command": command}), allowed=[COMMAND])
    assert len(started) == 1 and not alive(started[0])

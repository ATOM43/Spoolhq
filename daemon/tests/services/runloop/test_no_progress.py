"""When a retry that fails counts as no progress: only when exactly the same failed (T127)."""

import dataclasses
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.gates import GateRun, GateStatus
from spoolhq.services.gates.model import GateName
from spoolhq.services.gates.output import build_excerpt, failing_tests
from spoolhq.services.runloop.failing import shown
from spoolhq.services.runloop.failures import NO_PROGRESS, Failure, FailureClass
from spoolhq.services.runs import Run, RunRegistry, RunStatus
from tests.services.runloop.conftest import (
    PASSING,
    LoopFactory,
    Transcripts,
    failing,
    gate_result,
)

Drive = Callable[..., tuple[Run, list[str]]]
Output = Callable[[str], str]
CARGO = (Path(__file__).parents[1] / "gates" / "cargo_test.log").read_text(encoding="utf-8")


def rust(test: str) -> str:
    return (
        "     Running tests/cli.rs (target/debug/deps/cli-7d825f5d60473bc5)\n\n"
        f"test {test} ... FAILED\n\nfailures:\n\n---- {test} stdout ----\n"
        f"thread '{test}' (8266) panicked at tests/cli.rs:1:26:\nexit 2\n\n\n"
        f"failures:\n    {test}\n\ntest result: FAILED. 0 passed; 1 failed\n"
    )


def python(test: str) -> str:
    return f"E   assert 1 == 2\nFAILED tests/t.py::{test} - assert 1 == 2\n1 failed in 0.12s\n"


def vitest(test: str) -> str:
    return f" FAIL  src/a.test.ts > {test}\nAssertionError: expected 1 to be 2\n"


def printed(output: str, number: int = 1, name: GateName = "test") -> GateRun:
    """A gate run whose ``name`` gate failed with ``output``, as attempt ``number`` stores it."""
    log = f"runs/T01/{number:03}/{name}.log"
    failed = dataclasses.replace(
        gate_result(name, GateStatus.FAILED, failing_tests(output)),
        excerpt=build_excerpt(output, log=log),
    )
    return GateRun(tuple(failed if r.name == name else r for r in PASSING.results))


@pytest.fixture
def drive(make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry) -> Drive:
    """Run a ticket whose attempts end with these gate runs; the run and its prompts."""

    def run(*gates: GateRun) -> tuple[Run, list[str]]:
        loop, _ = make_loop(
            [transcripts.implement() for _ in range(4)],
            [transcripts.review("approve")],
            gates=list(gates),
        )
        loop.start("demo", "next")
        loop.wait("demo")
        calls = loop.agents.implementer.calls  # type: ignore[attr-defined]
        return registry.get("demo").run_log.get_run(1), [str(call[0]) for call in calls]

    return run


@pytest.mark.parametrize("output", [rust, python, vitest])
def test_a_retry_that_fails_on_another_test_goes_on(drive: Drive, output: Output) -> None:
    run, prompts = drive(printed(output("a")), printed(output("b"), 2), PASSING)
    assert run.status is RunStatus.DONE and len(prompts) == 3


@pytest.mark.parametrize(
    ("output", "name"),
    [
        (rust, "tests/cli.rs: a"),
        (python, "tests/t.py::a"),
        (vitest, "src/a.test.ts > a"),
    ],
)
def test_a_retry_that_fails_identically_stops_and_names_the_test(
    drive: Drive, output: Output, name: str
) -> None:
    run, prompts = drive(printed(output("a")), printed(output("a"), 2), PASSING)
    assert (run.status, run.reason) == (
        RunStatus.BLOCKED,
        f"no progress: attempts 1 and 2 failed the same way, test (test): {name}",
    )
    assert len(prompts) == 2


@pytest.mark.parametrize("output", [rust, python, vitest])
def test_another_test_each_time_ends_at_the_retry_limit(
    drive: Drive, registry: RunRegistry, output: Output
) -> None:
    run, prompts = drive(*(printed(output(t), n) for n, t in enumerate("abcd", start=1)))
    assert run.status is RunStatus.BLOCKED and len(prompts) == 4
    assert str(run.reason).startswith("gates failed after 3 retries")
    attempts = registry.get("demo").run_log.list_attempts(run.id)
    assert all((a.failure or {}).get("stop") is None for a in attempts)


def test_another_message_of_the_same_test_goes_on(drive: Drive) -> None:
    other = CARGO.replace("left: 1", "left: 3")
    run, _ = drive(printed(CARGO), printed(other, 2), PASSING)
    assert run.status is RunStatus.DONE


def test_the_reason_names_at_most_three_tests(drive: Drive) -> None:
    gates = failing("t::a", "t::b\x1b[31m\nx", "t::" + "c" * 10_000, "t::d", "t::e")
    run, _ = drive(gates, gates)
    reason = str(run.reason)
    assert "test (test): t::a, t::b[31m x, t::ccc" in reason
    assert reason.endswith("c… and 2 more")
    assert reason.isprintable() and len(reason) < 400


@pytest.mark.parametrize("same", [True, False])
def test_lint_errors_on_shifted_lines_are_the_same(drive: Drive, same: bool) -> None:
    line = "src/app.py:{}:1: error: Name '{}' is not defined\n"
    first = printed(line.format(3, "x"), 1, "lint")
    second = printed(line.format(9, "x" if same else "y"), 2, "lint")
    run, _ = drive(first, second, PASSING)
    assert (run.status is RunStatus.BLOCKED) is same
    if same:
        assert str(run.reason).endswith("failed the same way, lint (lint)")


@pytest.mark.parametrize("same", [True, False])
def test_output_no_rule_knows_is_compared_as_a_whole(drive: Drive, same: bool) -> None:
    second = printed("it broke here\n" if same else "it broke there\n", 2)
    run, _ = drive(printed("it broke here\n"), second, PASSING)
    assert (run.status is RunStatus.BLOCKED) is same


def test_the_record_holds_only_a_hash(drive: Drive, registry: RunRegistry) -> None:
    run, _ = drive(printed(CARGO), printed(CARGO, 2))
    failure = registry.get("demo").run_log.list_attempts(run.id)[-1].failure
    assert failure is not None
    detail = failure.pop("detail")
    assert len(detail) == 64 and set(detail) <= set("0123456789abcdef")
    assert failure == {
        "class": "test",
        "failed": ["test"],
        "fingerprint": "test:test",
        "stop": NO_PROGRESS,
    }


def test_an_older_attempt_without_a_detail_is_never_the_same(
    drive: Drive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record, records = Failure.record, []

    def first_is_old(self: Failure, stop: str | None = None) -> dict[str, object]:
        data = record(self, stop)
        records.append(data)
        if len(records) == 1:
            del data["detail"]
        return data

    monkeypatch.setattr(Failure, "record", first_is_old)
    run, prompts = drive(printed(CARGO), printed(CARGO, 2), PASSING)
    assert run.status is RunStatus.DONE and len(prompts) == 3


def test_a_failure_without_gate_output_is_compared_by_its_fingerprint() -> None:
    failure = Failure(FailureClass.REVIEW, ("item 1",))
    assert "detail" not in failure.record()
    assert failure.same_as({"class": "review", "fingerprint": "review:item 1"})
    assert not failure.same_as({"class": "review", "fingerprint": "review:item 2"})
    assert not failure.same_as(None)


# --- the retry prompt ---------------------------------------------------------------------


def test_the_retry_prompt_lists_rust_tests_and_what_changed(drive: Drive) -> None:
    second = CARGO.replace("tests::returns_err", "tests::other").replace(
        "     Running tests/cli.rs", "     Running tests/web.rs"
    )
    _, prompts = drive(printed(CARGO), printed(second, 2), PASSING)
    assert "\n- `src/lib.rs: tests::returns_err`\n- `tests/cli.rs: cli_fails`\n" in prompts[1]
    assert "failing tests changed" not in prompts[1]
    assert "The failing tests changed since attempt 1." in prompts[2]
    assert (
        "\n- Fixed: `src/lib.rs: tests::returns_err`, `tests/cli.rs: cli_fails`\n"
        "- New: `src/lib.rs: tests::other`, `tests/web.rs: cli_fails`\n"
        "- Still failing: `src/lib.rs: tests::bad_value`\n"
    ) in prompts[2]


def test_the_prompt_says_nothing_when_the_same_tests_fail(drive: Drive) -> None:
    _, prompts = drive(printed(CARGO), printed(CARGO.replace("left: 1", "left: 3"), 2), PASSING)
    assert "failing tests changed" not in prompts[2]


def test_a_broken_build_fixes_no_test_and_a_passing_gate_does(drive: Drive) -> None:
    broken = printed("error: could not compile `ct`\n", 2)
    _, prompts = drive(printed(rust("a")), broken, PASSING)
    assert "failing tests changed" not in prompts[2]


def test_tests_that_pass_while_lint_fails_are_fixed(drive: Drive) -> None:
    _, prompts = drive(printed(rust("a")), printed("a.py:1: error: x\n", 2, "lint"), PASSING)
    assert "- Fixed: `tests/cli.rs: a`\n- New: none\n- Still failing: none\n" in prompts[2]


def test_the_prompt_shortens_names_and_lists(drive: Drive) -> None:
    many = failing("t::a\x07\nb", "t::" + "c" * 10_000, *(f"t::{n}" for n in range(30)))
    _, prompts = drive(failing("t::z"), many, PASSING)
    assert "- `t::a b`\n" in prompts[2]
    changed = prompts[2].split("The failing tests changed", 1)[1]
    assert "`t::17` and 12 more\n" in changed
    listed = prompts[2].split("Failing tests:", 1)[1].split("just test", 1)[0]
    assert "c" * 301 not in listed and "\x07" not in listed


def test_a_short_printable_name_is_shown_as_it_is() -> None:
    assert shown("t.py::a[x  y]") == "t.py::a[x  y]"

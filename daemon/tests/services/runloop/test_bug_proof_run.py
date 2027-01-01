"""Whole runs of a bug's ticket: what the proof sends back, hands to the reviewer and keeps, and
that no other ticket has it (T146). The gates on the branch are fakes, the proof is real."""

import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.gates import Bubblewrap, GateRun
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import LocalIntegrator, RunLoop, sandbox
from spoolhq.services.runloop.bug_proof import LABEL, NO_TEST, PASSES
from spoolhq.services.runloop.pr_body import pull_request_body
from spoolhq.services.runs import RunRegistry, RunStatus
from spoolhq.services.tickets import read_ticket
from tests.conftest import commit_file, git_identity  # noqa: F401 - a fixture
from tests.services.runloop.conftest import (
    LINT_FAILING,
    PASSING,
    LoopFactory,
    ManualClock,
    Transcripts,
    failing,
)
from tests.services.runloop.test_bug_proof import FAILS, FIX, LIMIT, NOTHING, OLD, PYTEST, SHOWS
from tests.services.runloop.test_feature_prompts import with_feature
from tests.services.runloop.test_integration import hooked
from tests.services.runloop.test_notes_files import loop_prompts, outcome, run
from tests.services.runloop.test_quality import gates_json
from tests.services.runloop.test_setup import setup_json

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

RULE = (
    "- This ticket fixes a bug. Write the test first: it does what the report says and expects "
    "what should happen. SpoolHQ also runs the tests that you change on the code without the fix, "
    "and one of them must fail there. So use in the test only what was there before the fix: a "
    "function, a file or a package that the fix adds isn't there. When no test can show the bug, "
    "say why in the run note.\n"
)


@pytest.fixture
def desk(repo: Path, project: Path, projects_dir: Path) -> None:
    for name, text in OLD.items():
        commit_file(repo, name, text, name)
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = PYTEST
    save_project(settings, projects_dir=projects_dir)


@pytest.fixture
def a_bug(desk: None, project: Path, projects_dir: Path) -> None:
    with_feature(project, projects_dir, "The fifth loan is refused.", "bug")


def proof_row(data: dict[str, Any]) -> dict[str, Any]:
    *_, last = data["results"]
    assert last["name"] == "bug_proof"
    return dict(last)


def reviews(loop: RunLoop) -> list[str]:
    return [prompt for prompt, _ in loop.agents.reviewer.calls]  # type: ignore[union-attr]


@pytest.mark.usefixtures("a_bug")
def test_a_test_that_shows_nothing_goes_back_and_a_right_one_goes_on(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    projects_dir: Path,
) -> None:
    loop, _ = make_loop(
        [transcripts.implement(NOTHING), transcripts.implement(SHOWS)],
        [transcripts.review("approve", file="desk.py")],
        integrator=LocalIntegrator(clock=clock),
    )
    run(loop)
    status, _, attempts = outcome(registry)
    assert (status, attempts) == (
        RunStatus.DONE,
        [("initial", "gates_failed"), ("gate_retry", "approved")],
    )
    log = registry.get("demo").run_log
    first = log.list_attempts(log.list_runs()[0].id)[0]
    assert first.failure is not None
    assert (first.failure["class"], first.failure["failed"]) == ("bug_proof", ["bug_proof"])
    prompt, retry = loop_prompts(loop)
    assert prompt.count(RULE) == retry.count(RULE) == 1
    said = f"The built-in gate ({LABEL}) failed:\n\n```\n{PASSES}\n\nSpoolHQ put the test files"
    assert said in retry and "Failing tests:" not in retry
    sent = gates_json(registry, 0)
    assert proof_row(sent)["status"] == "failed" and not sent["passed"]
    good = gates_json(registry, 1)
    assert proof_row(good)["excerpt"].startswith(f"{FAILS}\n\n")
    assert proof_row(good)["failing_tests"] == []
    assert good["bug_proof"]["key"][0] in (repo / ".git/logs/refs/heads/main").read_text("utf-8")  # type: ignore[index]
    [review] = reviews(loop)
    block = review.split("\n<bug_proof>\n")[1].split("\n</bug_proof>\n")[0]
    assert block.startswith(f"passed: {FAILS}\n\nTests that failed there:\n\n- `tests/")
    assert "assert False" in block and "run note" not in block
    shown = CliRunner().invoke(app, ["runs", "show", "demo", "1"])
    assert f"Bug proof:\n  1  ✗ {PASSES}\n  2  ✓ {FAILS}\n" in shown.output
    path = projects_dir / "demo" / "tickets/T01-say-hello.md"
    body = pull_request_body(read_ticket(path), 1, {}, good)
    assert "| bug proof | ✅ pass |" in body


@pytest.mark.usefixtures("a_bug")
def test_the_same_tests_again_stop_the_ticket_for_no_progress(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    more = {**NOTHING, "desk.py": FIX["desk.py"] + "# more\n"}
    loop, _ = make_loop([transcripts.implement(NOTHING), transcripts.implement(more)])
    run(loop)
    status, reason, attempts = outcome(registry)
    assert (status, len(attempts)) == (RunStatus.BLOCKED, 2)
    assert "no progress" in (reason or "")
    assert (
        "(as in attempt 1: nothing it depends on changed)"
        in proof_row(gates_json(registry, 1))["excerpt"]
    )


@pytest.mark.usefixtures("a_bug")
def test_other_tests_that_show_nothing_use_up_the_retries(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    files = [
        {**NOTHING, "tests/test_desk.py": NOTHING["tests/test_desk.py"] + "#\n" * n}
        for n in range(4)
    ]
    loop, _ = make_loop([transcripts.implement(each) for each in files])
    run(loop)
    status, reason, attempts = outcome(registry)
    assert status is RunStatus.BLOCKED and "no progress" not in (reason or "")
    assert len(attempts) > 2 and {ended for _, ended in attempts} == {"gates_failed"}


@pytest.mark.usefixtures("a_bug")
def test_what_cannot_be_decided_is_the_reviewers(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    note = "Only a full shelf shows it, and no test can fill one."
    loop, _ = make_loop(
        [transcripts.implement(FIX, note=note)], [transcripts.review("approve", file="desk.py")]
    )
    run(loop)
    status, _, attempts = outcome(registry)
    assert (status, attempts) == (RunStatus.DONE, [("initial", "approved")])
    [review] = reviews(loop)
    block = review.split("\n<bug_proof>\n")[1].split("\n</bug_proof>\n")[0]
    assert block.startswith(f"not_checked: {NO_TEST}\n") and note in block
    assert note not in review.replace(block, "")
    events = registry.get("demo").run_log.events_since(0, run_id=1)
    lines = [str(event.payload.get("text")) for event in events]
    said = f"gates · ✓ passed · ? bug proof: {NO_TEST}"
    assert any(said in line for line in lines)


@pytest.mark.usefixtures("a_bug")
@pytest.mark.parametrize("gates", [failing("t.py::a"), LINT_FAILING])
def test_it_waits_for_the_branchs_own_gates(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, gates: GateRun
) -> None:
    loop, _ = make_loop(
        [transcripts.implement(SHOWS)] * 2,
        [transcripts.review("approve", file="desk.py")],
        gates=[gates, PASSING],
    )
    run(loop)
    first, second = gates_json(registry, 0), gates_json(registry, 1)
    assert proof_row(first)["status"] == "skipped"
    assert proof_row(second)["status"] == "passed"


@pytest.mark.usefixtures("a_bug")
def test_main_moving_before_the_merge_changes_nothing_about_it(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from spoolhq.services.runloop import bug_proof

    proofs: list[int] = []
    prove = bug_proof.prove
    monkeypatch.setattr(
        bug_proof, "prove", lambda ctx, made: proofs.append(made.number) or prove(ctx, made)
    )
    # Even one that fixes the same thing, after which the tests would pass on main.
    reviewer, _ = hooked(
        [transcripts.review("approve", file="desk.py")],
        lambda _n: commit_file(repo, "shelf.py", "x\n", "main moved"),
    )
    loop, gates = make_loop(
        [transcripts.implement(SHOWS)], reviewer, integrator=LocalIntegrator(clock=clock)
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.DONE
    assert proofs == [1] and len(gates.calls) == 2  # the other gates ran again
    data = gates_json(registry)
    assert proof_row(data)["excerpt"].startswith(f"{FAILS}\n\n")
    assert data["bug_proof"]["tests"] == ["tests/test_desk.py::test_limit"]  # type: ignore[index]


def other(kind: str, project: Path, projects_dir: Path) -> None:
    if kind == "feature":
        with_feature(project, projects_dir, "Lend five.", "feature")
    elif kind != "by hand":
        with_feature(project, projects_dir, "The fifth loan is refused.", "bug")
    if kind == "setup":
        setup_json(project)
    if kind == "gone":
        [brief] = project.glob("*/B01-*.md")
        brief.unlink()


@pytest.mark.usefixtures("desk")
@pytest.mark.parametrize("kind", ["feature", "by hand", "setup", "gone"])
def test_no_other_ticket_has_the_gate(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
    kind: str,
) -> None:
    other(kind, project, projects_dir)
    loop, _ = make_loop(
        [transcripts.implement(NOTHING)], [transcripts.review("approve", file="desk.py")]
    )
    run(loop)
    data = gates_json(registry)
    assert "bug_proof" not in data
    assert "bug_proof" not in {row["name"] for row in data["results"]}  # type: ignore[attr-defined]
    prompts = [*loop_prompts(loop), *reviews(loop)]
    assert len(prompts) == 2
    for prompt in prompts:
        assert "bug_proof" not in prompt and "This ticket fixes a bug" not in prompt
        assert "without the fix" not in prompt


@pytest.mark.skipif(sys.platform != "linux", reason="bubblewrap exists only on Linux")
@pytest.mark.usefixtures("a_bug")
def test_the_tests_run_in_the_gates_sandbox(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    box = Bubblewrap(home, tmp_path / "gate-cache")
    monkeypatch.setattr(sandbox, "gate_sandbox", lambda project, home: box)
    outside = tmp_path / "outside.txt"
    test = (
        f"{LIMIT}\n\ndef test_outside():\n    open({outside.as_posix()!r}, 'w').close()\n"
        "\n\ndef test_network():\n    import socket\n"
        "    socket.create_connection(('198.51.100.1', 80), 2)\n"
    )
    loop, _ = make_loop(
        [transcripts.implement({**FIX, "tests/test_desk.py": test})],
        [transcripts.review("approve", file="desk.py")],
    )
    run(loop)
    output = gates_json(registry)["bug_proof"]["output"]  # type: ignore[index]
    assert "Network is unreachable" in output and not outside.exists()

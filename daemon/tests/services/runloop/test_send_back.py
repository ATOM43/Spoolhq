"""The resolver sends clear but unfinished work back with a note (T129), and an egress check
that fails pauses the run instead of blocking tickets."""

import dataclasses
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner, UnsafeSandboxError
from spoolhq.services.runloop import LocalIntegrator, describe_resolutions, ticket_history
from spoolhq.services.runloop.machine import retries_used
from spoolhq.services.runloop.resolutions import can_send_back, resolver_changes
from spoolhq.services.runloop.resolver_answer import RefusedResolution, parse_answer
from spoolhq.services.runs import AttemptKind, AttemptStatus, EventKind, RunRegistry, RunStatus
from tests.services.runloop.conftest import (
    PASSING,
    GateResult,
    GateRun,
    Hooked,
    LoopFactory,
    ManualClock,
    Transcripts,
    failing,
)
from tests.services.runloop.test_notes_files import loop_prompts, outcome, run
from tests.services.runloop.test_resolver import ITEM_EDIT, answer, found, limits
from tests.services.runloop.test_unattended import configure, log_of, status

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

LEFT = "test_hello.py expects 'hi' where the ticket says 'hello'; it must expect 'hello'."
NOTHING = {"README.md": "# demo\n"}
"""A write that changes nothing: with uncommitted work the resolver isn't asked at all."""
SEND_BACK = {"action": "send_back", "reason": "the ticket is clear", "note": LEFT}


@pytest.fixture(autouse=True)
def resolving(project: Path, projects_dir: Path) -> None:
    configure(projects_dir, resolve_blocks=True)


def failed(detail: str) -> GateRun:
    """The same test failing with another message each time."""
    *passed, last = failing("t::a").results
    return GateRun((*passed, GateResult(**{**last.__dict__, "detail": detail})))


def test_after_a_failed_test_the_next_attempt_gets_the_note_and_merges_unasked(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    limits(projects_dir, gate_retries=1)
    work = [transcripts.implement()] * 2
    work += [answer(transcripts, SEND_BACK), transcripts.implement(), transcripts.implement()]
    loop, _ = make_loop(
        work,
        [transcripts.review("approve")] * 3,
        gates=[failed("a"), failed("b"), failed("c"), PASSING],
        integrator=LocalIntegrator(clock=clock),
    )
    loop.start("demo", "all")
    loop.wait("demo")
    log = log_of(registry)
    first = log.list_runs(ticket_id="T01")[0]
    kinds = [a.kind.value for a in log.list_attempts(first.id)]
    # The retry after pr_changes shows that the retries were full again.
    assert kinds == ["initial", "gate_retry", "pr_changes", "gate_retry"]
    assert retries_used(log, first.id, AttemptKind.GATE_RETRY) == 1
    assert first.status is RunStatus.DONE, first.reason
    assert resolver_changes(log, "T01") is None
    asked, after = loop_prompts(loop)[2:4]
    assert '"action": "send_back"' in asked and "can't start a server or a browser" in asked
    assert f"an agent and not the user, sent the work back and says what is left: {LEFT}" in after

    titles = [e.title for e in ticket_history(log, "T01").entries]
    assert "Resolver · sent the work back" in titles
    shown = describe_resolutions(found(registry))
    assert not any(line.startswith("⚠") for line in shown) and "sent the work back" in shown[0]
    phases = [e.payload for e in log.events_since(0, limit=10_000) if "summary" in e.payload]
    assert phases[-1]["summary"]["tickets"][0]["reason"] == "Resolver · sent the work back"


def test_it_is_refused_after_a_usage_limit(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    limits(projects_dir, max_usage_pause_h=1)
    clock.advance(timedelta(hours=-5))
    loop, _ = make_loop(
        [transcripts.implement(NOTHING, outcome="usage_limit"), answer(transcripts, SEND_BACK)]
    )
    run(loop)
    assert outcome(registry)[0] is RunStatus.BLOCKED
    [refused] = found(registry)
    assert refused.status == "refused"
    assert refused.reason == "only work that failed a gate or a review can be sent back"
    asked = loop_prompts(loop)[1]
    assert "send_back" not in asked and "Send it back" not in asked


def test_only_work_that_failed_the_gates_or_a_review_can_be_sent_back(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    limits(projects_dir, gate_retries=0, max_resolutions=0)
    loop, _ = make_loop([transcripts.implement()], gates=[failing("t::a")])
    run(loop)
    [attempt] = log_of(registry).list_attempts(1)
    assert can_send_back(attempt)
    review = {**attempt.__dict__, "status": AttemptStatus.CHANGES_REQUESTED}
    assert can_send_back(type(attempt)(**{**review, "failure": {"class": "review"}}))
    # A reviewer that stopped early said nothing about the work.
    assert not can_send_back(type(attempt)(**{**review, "failure": {"class": "agent_error"}}))
    denied = {"class": "policy_denied"}
    assert not can_send_back(
        dataclasses.replace(attempt, status=AttemptStatus.ERROR, failure=denied)
    )
    no_agent = dataclasses.replace(attempt, prompt_sha256=None, input_tokens=0, output_tokens=0)
    assert not can_send_back(no_agent)  # an install that failed before it


@pytest.mark.parametrize(
    ("details", "acted"), [("aaaaaaa", 1), ("abcdefg", 2)], ids=["the same", "another each time"]
)
def test_one_failure_is_sent_back_once_and_never_more_than_the_limit(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    details: str,
    acted: int,
) -> None:
    limits(projects_dir, gate_retries=0)
    work: list[Path] = [transcripts.implement()]
    for _ in range(acted):
        work += [answer(transcripts, SEND_BACK), transcripts.implement()]
    loop, _ = make_loop(work, gates=[failed(d) for d in details])
    run(loop)
    state, reason, attempts = outcome(registry)
    assert (state, len(attempts)) == (RunStatus.BLOCKED, acted + 1)
    assert [r.status for r in found(registry)] == ["applied"] * acted
    assert reason is not None
    assert "Earlier, SpoolHQ's resolver sent the work back after this block: " in reason


@pytest.mark.parametrize("extra", [{"items": ITEM_EDIT["items"]}, {"cases": [{"name": "x"}]}])
def test_it_can_change_nothing_else(extra: dict[str, Any]) -> None:
    with pytest.raises(RefusedResolution, match="must carry only its own change"):
        parse_answer(_resolution({**SEND_BACK, **extra}))
    with pytest.raises(RefusedResolution, match="must carry only its own change: nothing"):
        parse_answer(_resolution({"action": "send_back", "reason": "clear"}))


def _resolution(data: dict[str, Any]) -> str:
    return f"<resolution>{json.dumps(data)}</resolution>"


# --- SpoolHQ's own failure ------------------------------------------------------------


def test_an_egress_check_that_cant_run_pauses_the_run_and_blocks_nothing(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry, projects_dir: Path
) -> None:
    broken = ["egress check: couldn't run in the sandbox on linux, exit 1: ImportError: x."]

    def check(_policy: AgentPolicy) -> None:
        if broken:
            raise UnsafeSandboxError(broken.pop())

    fake = FakeRunner([transcripts.implement()] * 3)
    loop, _ = make_loop(Hooked(fake, check), [transcripts.review("approve")] * 3)
    loop.start("demo", "all")
    loop.wait("demo")
    log = log_of(registry)
    [only] = log.list_runs()  # T02 never started
    assert only.status is RunStatus.PAUSED
    assert only.reason == (
        "SpoolHQ can't start its agents safely: egress check: couldn't run in the sandbox on "
        "linux, exit 1: ImportError: x. Fix or update SpoolHQ, then resume the run"
    )
    assert [status(projects_dir, t) for t in ("T01", "T02")] == ["running", "ready"]
    [attempt] = log.list_attempts(only.id)
    assert (attempt.status, attempt.failure) == (AttemptStatus.INTERRUPTED, None)
    assert found(registry) == [] and fake.calls == []
    assert not [e for e in log.events_since(0, limit=10_000) if e.kind is EventKind.RESOLUTION]

    loop.resume("demo")
    loop.wait("demo")
    assert log.get_run(only.id).status is RunStatus.DONE
    assert retries_used(log, only.id, AttemptKind.GATE_RETRY) == 0
    assert status(projects_dir, "T01") == "done"

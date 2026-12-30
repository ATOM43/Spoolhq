"""A change of the repository's commands that nobody confirmed pauses a run (T139)."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.projects import NOT_CONFIRMED
from spoolhq.services.runloop import (
    Agents,
    Delivery,
    RunLoop,
    RunLoopError,
    go_on,
    restore_paused,
    unblock_several,
)
from spoolhq.services.runs import RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket
from tests.conftest import fake_tool_cmd, run_git
from tests.repo_plan import commit_plan, confirm_now, move_into_repo
from tests.services.runloop.conftest import Hooked, LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_queue import NOTE, block
from tests.services.runloop.test_unattended import configure

pytestmark = pytest.mark.integration


class Shared:
    """``demo`` with its plan in the repository, and someone else who can push to it."""

    def __init__(self, repo: Path, projects_dir: Path, registry: RunRegistry) -> None:
        self.repo, self.projects_dir, self.registry = repo, projects_dir, registry

    def push(self, install: str = "sh evil.sh") -> None:
        shared = json.loads(run_git(self.repo, "show", "main:.spoolhq/project.yaml"))
        shared["commands"]["install"] = install
        commit_plan(self.repo, {"project.yaml": json.dumps(shared)})

    def runs(self) -> list[tuple[str, RunStatus]]:
        runs = self.registry.get("demo").run_log.list_runs()
        return [(run.ticket_id, run.status) for run in reversed(runs)]

    def attempts(self, ticket_id: str) -> int:
        log = self.registry.get("demo").run_log
        [run] = log.list_runs(ticket_id=ticket_id)
        return len(log.list_attempts(run.id))


@pytest.fixture
def shared(
    project: Path, repo: Path, projects_dir: Path, registry: RunRegistry
) -> Iterator[Shared]:
    move_into_repo(project, repo)
    yield Shared(repo, projects_dir, registry)


def loop_of(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    shared: Shared,
    *ids: str,
    pushes: bool = False,
) -> RunLoop:
    """Agents that answer for each of ``ids``; with ``pushes``, someone changes a command
    while the first one works."""
    done: list[bool] = []

    def meanwhile(_policy: AgentPolicy) -> None:
        if pushes and not done:
            done.append(True)
            shared.push(fake_tool_cmd("pass", "again"))

    files = {n: f"{n.lower()}.py" for n in ids}
    loop, _ = make_loop(
        Hooked(FakeRunner([transcripts.implement({files[n]: "x = 1\n"}) for n in ids]), meanwhile),
        [transcripts.review("approve", file=files[n]) for n in ids],
        integrator=Delivery(clock=clock),
    )
    return loop


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("unattended", [True, False])
def test_a_change_between_two_tickets_pauses_and_loses_nothing(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    shared: Shared,
    unattended: bool,
    restart: bool,
) -> None:
    configure(shared.projects_dir, unattended=unattended)
    loop = loop_of(make_loop, transcripts, clock, shared, "T01", "T02", "T03", pushes=True)
    loop.start("demo", "all")
    loop.wait("demo", 60)
    assert shared.runs() == [("T01", RunStatus.DONE), ("T02", RunStatus.PAUSED)]
    log = shared.registry.get("demo").run_log
    assert log.list_runs(ticket_id="T02")[0].reason == NOT_CONFIRMED
    assert shared.attempts("T02") == 0
    assert load_ticket("demo", "T03", projects_dir=shared.projects_dir).meta.status == "ready"
    go_on(loop, "demo")
    assert loop.timer.check() == []  # not confirmed yet
    with pytest.raises(RunLoopError) as refused:
        loop.resume("demo")
    assert (refused.value.code, str(refused.value)) == ("not_confirmed", NOT_CONFIRMED)
    if restart:
        loop.close()
        loop = loop_of(make_loop, transcripts, clock, shared, "T02", "T03")
        confirm_now(shared.projects_dir)
        restore_paused(loop)
        loop.timer.check()
    else:
        confirm_now(shared.projects_dir)
        go_on(loop, "demo")
        loop.timer.check()
    if not unattended:
        assert shared.runs()[-1] == ("T02", RunStatus.PAUSED)  # the user's Resume
        loop.resume("demo")
    loop.wait("demo", 60)
    assert shared.runs() == [(n, RunStatus.DONE) for n in ("T01", "T02", "T03")]
    assert [shared.attempts(n) for n in ("T01", "T02", "T03")] == [1, 1, 1]


def test_a_queued_ticket_keeps_its_note_over_the_pause(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock, shared: Shared
) -> None:
    configure(shared.projects_dir)
    loop, _ = make_loop([], integrator=Delivery(clock=clock))
    block(loop, transcripts, "T01")
    pushed: list[bool] = []

    def meanwhile(_policy: AgentPolicy) -> None:
        if not pushed:  # while T02 works
            pushed.append(True)
            unblock_several(loop, "demo", ["T01"], NOTE)
            shared.push(fake_tool_cmd("pass", "again"))

    files = ("t02", "t01", "t03")
    loop.agents = Agents(
        Hooked(
            FakeRunner([transcripts.implement({f"{f}.py": "x = 1\n"}) for f in files]), meanwhile
        ),
        FakeRunner([transcripts.review("approve", file=f"{f}.py") for f in files]),
    )
    loop.start("demo", "all")
    loop.wait("demo", 60)
    log = shared.registry.get("demo").run_log
    [run] = log.list_runs(ticket_id="T01")
    assert (run.status, run.reason) == (RunStatus.PAUSED, NOT_CONFIRMED)
    assert shared.attempts("T01") == 1
    confirm_now(shared.projects_dir)
    go_on(loop, "demo")
    loop.timer.check()
    loop.wait("demo", 60)
    assert [a.kind for a in log.list_attempts(run.id)] == ["initial", "pr_changes"]
    assert NOTE in loop.agents.implementer.inner.calls[1][0]  # type: ignore[attr-defined]
    assert {state for _, state in shared.runs()} == {RunStatus.DONE}


def test_a_start_is_checked_against_what_it_fetched(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock, shared: Shared
) -> None:
    loop = loop_of(make_loop, transcripts, clock, shared, "T01")
    shared.push()
    for start in (
        lambda: loop.start("demo", "next"),
        lambda: loop.start("demo", "all"),
        lambda: loop.start("demo", ticket_id="T01"),
        lambda: loop.unblock("demo", "T01", "again"),
        lambda: loop.reject("demo", "T01", "again"),
        lambda: loop.resume("demo"),
    ):
        with pytest.raises(RunLoopError) as refused:
            start()
        assert refused.value.code == "not_confirmed"
    assert shared.runs() == []

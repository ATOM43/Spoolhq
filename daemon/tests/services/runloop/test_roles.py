"""Every role's agent is checked before a run, and losing one during a run pauses it (T79)."""

import dataclasses
import threading
from collections.abc import Callable, Iterator, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import (
    AgentPolicy,
    BackendInfo,
    BackendUnavailableError,
    Budget,
    FakeRunner,
    RunResult,
)
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import (
    AgentNotReadyError,
    Delivery,
    DraftJobs,
    IntegrationResult,
    Integrator,
    PlanJobs,
    RunContext,
    RunLoop,
    RunLoopError,
)
from spoolhq.services.runloop.machine import retries_used
from spoolhq.services.runloop.polling import GitHubPoller
from spoolhq.services.runs import AttemptKind, EventKind, RunLog, RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket
from tests.conftest import DASHBOARD_PLAN, FakeBackend, run_git
from tests.services.runloop.conftest import (
    PASSING,
    FakeGates,
    ManualClock,
    Merging,
    Transcripts,
)
from tests.services.runloop.test_model import set_roles
from tests.services.runloop.test_pull_requests import FakeGitHub, bare, fake, token  # noqa: F401
from tests.services.runloop.test_unattended import configure, summaries

GONE = "not logged in; run: fake login"
LOST = "Fix it, then resume"


class Switched(FakeRunner):
    """A fake backend that can go away: ``down`` is why it can't run now, and ``lose_at`` the
    ``run`` call (from 1) at which it goes."""

    def __init__(self, transcript: Path | Sequence[Path], name: str) -> None:
        super().__init__(transcript, name=name)
        self.down: str | None = None
        self.lose_at = 0
        self.asked = 0

    def detect(self) -> BackendInfo:
        info = super().detect()
        return (
            info
            if self.down is None
            else dataclasses.replace(info, logged_in=False, reason=self.down)
        )

    def run(
        self,
        prompt: str,
        policy: AgentPolicy,
        budget: Budget,
        *,
        model: str | None = None,
        on_event: EventCallback,
        on_raw: RawCallback | None = None,
        cancel: threading.Event,
    ) -> RunResult:
        self.asked += 1
        if self.asked == self.lose_at:
            self.down = GONE
        if self.down is not None:
            raise BackendUnavailableError(self.down)
        return super().run(
            prompt, policy, budget, model=model, on_event=on_event, on_raw=on_raw, cancel=cancel
        )


@dataclasses.dataclass
class Setup:
    loop: RunLoop
    implementer: Switched
    reviewer: Switched
    planner: Switched
    log: RunLog
    projects_dir: Path
    worktree: Path

    def status(self, ticket_id: str = "T01") -> str:
        return load_ticket("demo", ticket_id, projects_dir=self.projects_dir).meta.status

    def state(self) -> tuple[Any, ...]:
        """All a refusal must leave as it was."""
        runs = self.log.list_runs()
        head = run_git(self.worktree, "rev-parse", "HEAD") if self.worktree.is_dir() else None
        events = [e.id for e in self.log.events_since(0, limit=10_000)]
        return self.status(), runs, head, events

    def phases(self) -> list[str]:
        events = self.log.events_since(0, limit=10_000)
        return [str(e.payload["text"]) for e in events if e.kind is EventKind.RUN_PHASE]


MakeSetup = Callable[..., Setup]


@pytest.fixture
def make(
    fake_backend: FakeBackend,
    registry: RunRegistry,
    projects_dir: Path,
    worktrees: Path,
    home: Path,
    clock: ManualClock,
) -> Iterator[MakeSetup]:
    """The loop as the daemon builds it: the agents come from ``project.yaml``."""
    loops: list[RunLoop] = []

    def build(
        implementer: Path | Sequence[Path],
        reviewer: Path | Sequence[Path],
        *,
        integrator: Integrator | None = None,
    ) -> Setup:
        runners = {
            "implementer": Switched(implementer, "fake-implementer"),
            "reviewer": Switched(reviewer, "fake-reviewer"),
            "planner": Switched(DASHBOARD_PLAN, "fake-planner"),
        }
        for runner in runners.values():
            fake_backend(runner.name, runner)
        set_roles(projects_dir, **{role: runner.name for role, runner in runners.items()})
        loop = RunLoop(
            registry,
            projects_dir=projects_dir,
            worktrees_dir=worktrees,
            home=home,
            integrator=integrator or Merging(),
            clock=clock,
            gates=FakeGates([PASSING]),
            poll_s=3600,
        )
        loops.append(loop)
        log = registry.get("demo").run_log
        return Setup(
            loop, **runners, log=log, projects_dir=projects_dir, worktree=worktrees / "demo" / "T01"
        )

    yield build
    for loop in loops:
        loop.close()


def refused(role: str, call: Callable[[], object]) -> None:
    with pytest.raises(RunLoopError) as raised:
        call()
    assert str(raised.value) == f"the {role} can't run: {GONE}"


# --- before a run -----------------------------------------------------------------------


@pytest.mark.parametrize("role", ["planner", "implementer", "reviewer"])
def test_a_run_does_not_start_while_a_role_cannot_run(
    make: MakeSetup, transcripts: Transcripts, worktrees: Path, role: str
) -> None:
    demo = make(transcripts.implement(), transcripts.review("approve"))
    getattr(demo, role).down = GONE
    refused(role, lambda: demo.loop.start("demo"))
    assert demo.log.list_runs() == []
    assert demo.status() == "ready"
    assert not list(worktrees.glob("*"))
    assert demo.implementer.asked == 0


@pytest.mark.integration
def test_resume_with_a_broken_role_changes_nothing(
    make: MakeSetup, transcripts: Transcripts
) -> None:
    demo = make(transcripts.implement(), transcripts.review("approve"))
    demo.implementer.lose_at = 1
    demo.loop.start("demo")
    demo.loop.wait("demo")
    demo.implementer.down, demo.reviewer.down = None, GONE
    before = demo.state()
    assert before[0] == "running" and before[1][0].status is RunStatus.PAUSED

    refused("reviewer", lambda: demo.loop.resume("demo"))
    assert demo.state() == before


@pytest.mark.integration
def test_unblock_with_a_broken_role_changes_nothing(
    make: MakeSetup, transcripts: Transcripts
) -> None:
    demo = make(transcripts.implement(outcome="error"), transcripts.review("approve"))
    demo.loop.start("demo")
    demo.loop.wait("demo")
    demo.reviewer.down = GONE
    before = demo.state()
    assert before[0] == "blocked" and before[2] is not None

    refused("reviewer", lambda: demo.loop.unblock("demo", "T01", "try again"))
    assert demo.state() == before


@pytest.mark.integration
def test_with_a_broken_reviewer_reject_changes_nothing_and_approve_still_merges(
    make: MakeSetup, transcripts: Transcripts, clock: ManualClock, repo: Path
) -> None:
    demo = make(
        transcripts.implement(), transcripts.review("unreadable"), integrator=Delivery(clock=clock)
    )
    demo.loop.start("demo")
    demo.loop.wait("demo")
    demo.reviewer.down = GONE
    before = demo.state()
    assert before[0] == "awaiting_approval" and before[2] is not None

    refused("reviewer", lambda: demo.loop.reject("demo", "T01", "rename it"))
    assert demo.state() == before

    demo.loop.approve("demo", "T01")
    demo.loop.wait("demo")
    assert demo.status() == "done"
    assert run_git(repo, "log", "-1", "--format=%s", "main").strip() == "T01: Say hello T01"


@pytest.mark.integration
def test_changes_requested_on_a_pull_request_wait_for_a_broken_role(
    make: MakeSetup,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    fake: FakeGitHub,  # noqa: F811
    token: str,  # noqa: F811
) -> None:
    demo = make(
        [transcripts.implement(), transcripts.implement({"hello.py": "x = 2\n"})],
        transcripts.review("approve"),
        integrator=Delivery(clock=clock, github=fake.client),
    )
    demo.loop.start("demo")
    demo.loop.wait("demo")
    fake.request_changes(1, "rename it", [])
    demo.reviewer.down = GONE
    before = demo.state()
    poller = GitHubPoller(demo.loop, registry, github=fake.client, clock=clock)

    assert poller.sync("demo") == [f"T01: the reviewer can't run: {GONE}"]
    assert demo.state() == before

    demo.reviewer.down = None  # the review is still unanswered, so the next poll starts it
    assert poller.sync("demo") == ["T01: changes requested on PR #1; a new attempt started"]
    demo.loop.wait("demo")


# --- during a run -----------------------------------------------------------------------


@pytest.mark.integration
def test_losing_the_implementer_pauses_and_resume_finishes_the_ticket(
    make: MakeSetup, transcripts: Transcripts
) -> None:
    demo = make(transcripts.implement(), transcripts.review("approve"))
    demo.implementer.lose_at = 1
    run = demo.loop.start("demo")
    demo.loop.wait("demo")

    paused = demo.log.get_run(run.id)
    assert (paused.status, paused.reset_at) == (RunStatus.PAUSED, None)
    assert paused.reason == f"the implementer can't run: {GONE}. {LOST}"
    assert demo.loop.timer.due_at("demo") is None
    assert demo.status() == "running"
    assert demo.worktree.is_dir()

    demo.implementer.down = None
    demo.loop.resume("demo")
    demo.loop.wait("demo")
    assert demo.log.get_run(run.id).status is RunStatus.DONE
    attempts = demo.log.list_attempts(run.id)
    assert [(a.kind.value, a.status.value) for a in attempts] == [
        ("initial", "interrupted"),
        ("initial", "approved"),
    ]


@pytest.mark.integration
def test_losing_the_reviewer_keeps_the_work_and_uses_no_retry(
    make: MakeSetup, transcripts: Transcripts, projects_dir: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.limits.review_retries = 1
    save_project(settings, projects_dir=projects_dir)
    merging = Merging()
    demo = make(
        [transcripts.implement({"hello.py": f"x = {n}\n"}) for n in (1, 2, 2)],
        [transcripts.review("changes_requested", (True, False, True)), transcripts.review("ok")],
        integrator=merging,
    )
    demo.reviewer.lose_at = 2  # during the only review retry
    run = demo.loop.start("demo")
    demo.loop.wait("demo")

    paused = demo.log.get_run(run.id)
    assert paused.status is RunStatus.PAUSED
    assert paused.reason == f"the reviewer can't run: {GONE}. {LOST}"
    assert (demo.worktree / "hello.py").read_text(encoding="utf-8") == "x = 2\n"
    assert run_git(demo.worktree, "status", "--porcelain") == ""  # its work is committed
    assert retries_used(demo.log, run.id, AttemptKind.REVIEW_RETRY) == 0

    demo.reviewer.down = None
    demo.loop.resume("demo")
    demo.loop.wait("demo")
    assert demo.log.get_run(run.id).status is RunStatus.DONE
    assert [(a.kind.value, a.status.value) for a in demo.log.list_attempts(run.id)] == [
        ("initial", "changes_requested"),
        ("review_retry", "interrupted"),
        ("review_retry", "approved"),
    ]
    assert merging.calls == ["T01"]
    assert len(merging.commits["T01"]) == 2  # both attempts' work, nothing redone


@pytest.mark.integration
def test_cancelling_wins_over_a_backend_lost_at_the_same_moment(
    make: MakeSetup, transcripts: Transcripts
) -> None:
    demo = make(transcripts.implement(), transcripts.review("approve"))
    demo.implementer.lose_at = 1
    inner = demo.implementer.run

    def run(*args: Any, cancel: threading.Event, **kwargs: Any) -> RunResult:
        cancel.set()
        return inner(*args, cancel=cancel, **kwargs)

    demo.implementer.run = run  # type: ignore[method-assign]
    started = demo.loop.start("demo")
    demo.loop.wait("demo")
    assert demo.log.get_run(started.id).status is RunStatus.CANCELLED
    assert demo.status() == "ready"


@pytest.mark.integration
def test_any_other_exception_still_blocks(make: MakeSetup, transcripts: Transcripts) -> None:
    demo = make([], transcripts.review("approve"))  # the fake raises RuntimeError
    run = demo.loop.start("demo")
    demo.loop.wait("demo")
    blocked = demo.log.get_run(run.id)
    assert blocked.status is RunStatus.BLOCKED
    assert (blocked.reason or "").startswith("internal error: FakeRunner has only 0")
    assert demo.status() == "blocked"


# --- run all ----------------------------------------------------------------------------


@pytest.mark.integration
def test_an_unattended_run_stops_at_the_lost_backend_and_blocks_nothing(
    make: MakeSetup, transcripts: Transcripts, projects_dir: Path
) -> None:
    configure(projects_dir)
    demo = make(transcripts.implement(), transcripts.review("approve"))
    demo.implementer.lose_at = 1
    demo.loop.start("demo", "all")
    demo.loop.wait("demo")

    assert [demo.status(t) for t in ("T01", "T02", "T03")] == ["running", "ready", "ready"]
    assert len(demo.log.list_runs()) == 1
    [summary] = summaries(demo.log)
    assert summary["tickets"][0]["reason"] == (
        f"run paused: the implementer can't run: {GONE}. {LOST}"
    )

    demo.implementer.down = None  # and a resume goes on with the rest of the plan
    demo.loop.resume("demo")
    demo.loop.wait("demo")
    assert [demo.status(t) for t in ("T01", "T02", "T03")] == ["done"] * 3


@pytest.mark.integration
@pytest.mark.parametrize("unattended", [True, False])
def test_a_backend_lost_between_tickets_leaves_the_next_one_ready(
    make: MakeSetup, transcripts: Transcripts, projects_dir: Path, unattended: bool
) -> None:
    configure(projects_dir, unattended)

    class LosesTheReviewer(Merging):
        def integrate(self, ctx: RunContext) -> IntegrationResult:
            demo.reviewer.down = GONE
            return super().integrate(ctx)

    demo = make(
        transcripts.implement(), transcripts.review("approve"), integrator=LosesTheReviewer()
    )
    demo.loop.start("demo", "all")
    demo.loop.wait("demo")

    assert [demo.status(t) for t in ("T01", "T02", "T03")] == ["done", "ready", "ready"]
    [run] = demo.log.list_runs()
    assert run.status is RunStatus.DONE
    line = f"T02 · not started · the reviewer can't run: {GONE}. Fix it, then run again"
    assert line in demo.phases()
    if unattended:
        [summary] = summaries(demo.log)
        reasons = [row["reason"] for row in summary["tickets"]]
        assert reasons == ["", f"not reached: the reviewer can't run: {GONE}", "not reached"]


@pytest.mark.integration
def test_a_refused_scheduled_resume_shows_on_the_run(
    make: MakeSetup, transcripts: Transcripts, clock: ManualClock
) -> None:
    demo = make(
        [transcripts.implement(outcome="overloaded"), transcripts.implement()],
        transcripts.review("approve"),
    )
    run = demo.loop.start("demo")
    demo.loop.wait("demo")
    demo.reviewer.down = GONE
    clock.advance(timedelta(minutes=10))
    assert demo.loop.timer.check() == ["demo"]

    paused = demo.log.get_run(run.id)
    reason = f"the reviewer can't run: {GONE}"
    assert (paused.status, paused.reason, paused.reset_at) == (RunStatus.PAUSED, reason, None)
    assert demo.phases()[-1] == f"T01 · paused · the scheduled resume was refused: {reason}"
    assert demo.status() == "running"

    demo.reviewer.down = None  # still the active run: a person resumes it
    demo.loop.resume("demo")
    demo.loop.wait("demo")
    assert demo.log.get_run(run.id).status is RunStatus.DONE


# --- planning ---------------------------------------------------------------------------


def test_planning_and_drafting_need_only_the_planner(
    make: MakeSetup,
    transcripts: Transcripts,
    project: Path,
    projects_dir: Path,
    home: Path,
    registry: RunRegistry,
) -> None:
    (project / "CONTEXT.md").write_text("# Spec\n\nA dashboard.\n", encoding="utf-8")
    demo = make(transcripts.implement(), transcripts.review("approve"))
    plans = PlanJobs(registry, projects_dir=projects_dir, home=home)
    drafts = DraftJobs(registry, projects_dir=projects_dir, home=home, loop=demo.loop, plans=plans)
    demo.planner.down = GONE
    refused("planner", lambda: plans.start("demo"))
    with pytest.raises(AgentNotReadyError, match=f"the planner can't run: {GONE}"):
        drafts.start("demo", "add a page")
    assert demo.log.list_runs() == []

    demo.planner.down, demo.reviewer.down, demo.implementer.down = None, GONE, GONE
    try:
        run = plans.start("demo")
        plans.wait("demo", 30)
        assert demo.planner.calls
        assert demo.log.get_run(run.id).ended_at is not None
        job = drafts.start("demo", "add a page")
        drafts.wait("demo", job.id, 30)
    finally:
        drafts.close()
        plans.close()

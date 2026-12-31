"""A network outage pauses the run, which goes on by itself and uses no attempt (T158). The
bare repository that stands in for GitHub is renamed, and the fake transport is ``away``."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.git import PushResult, RemoteError, own
from spoolhq.services.git import push as real_push
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import (
    Delivery,
    GitHubPoller,
    RunLoop,
    RunLoopError,
    delivery,
    outage,
    restore_paused,
    roles,
    unblock_several,
)
from spoolhq.services.runs import EventKind, Run, RunLog, RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket
from tests.conftest import GITHUB_URL, Network, make_github_remote, run_git, write_hook
from tests.repo_plan import move_into_repo, snapshot
from tests.services.runloop.conftest import (
    INIT_TOOLS,
    REVIEW_TOOLS,
    Hooked,
    LoopFactory,
    ManualClock,
    Transcripts,
    _init,
    _result,
)
from tests.services.runloop.test_acceptance_run import (
    GOOD,
    author,
    test_command,  # noqa: F401 - command cases may run it
)
from tests.services.runloop.test_pull_requests import BRANCH, TOKEN, FakeGitHub
from tests.services.runloop.test_unattended import configure

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

IDS = ("T01", "T02", "T03")
MINUTE = timedelta(minutes=1)
PLANS = pytest.mark.parametrize("plan", ["machine", "repository"])
AWAY = "github.com can't be reached now. Check the connection and start again"


def git(repo: Path, *args: str) -> str:
    return run_git(repo, *args).strip()


class World:
    """``demo`` with a GitHub that can go away, and agents that answer for each ticket."""

    def __init__(
        self,
        repo: Path,
        project: Path,
        projects_dir: Path,
        network: Network,
        registry: RunRegistry,
        transcripts: Transcripts,
        clock: ManualClock,
        make_loop: LoopFactory,
    ) -> None:
        self.repo, self.workspace, self.projects_dir = repo, project, projects_dir
        self.network, self.registry = network, registry
        self.transcripts, self.clock, self.make_loop = transcripts, clock, make_loop
        self.bare = repo.parent / "remote.git"
        self.implementer = FakeRunner([])
        self.loop: RunLoop

    def setup(
        self, plan: str = "machine", *, cases: bool = False, unattended: bool = False
    ) -> None:
        settings = load_project("demo", projects_dir=self.projects_dir)
        settings.git.remote = GITHUB_URL
        save_project(settings, projects_dir=self.projects_dir)
        configure(self.projects_dir, unattended=unattended)
        for path in (self.workspace / "tickets").glob("*.md") if cases else ():
            text = path.read_text(encoding="utf-8")
            text = text.replace("estimate_h: 1\n", "estimate_h: 1\nneeds_examples: ''\n")
            path.write_text(text, encoding="utf-8", newline="\n")
        if plan == "repository":
            move_into_repo(self.workspace, self.repo)
        make_github_remote(self.repo, self.bare)

    def down(self) -> None:
        if not self.network.away:
            self.bare.rename(self.bare.with_name("away.git"))
            self.network.away = True

    def up(self) -> None:
        if self.network.away:
            self.bare.with_name("away.git").rename(self.bare)
            self.network.away = False

    def agents(
        self,
        *ids: str,
        cases: bool = False,
        integrator: Delivery | None = None,
        implementing: Callable[[int], None] = lambda _n: None,
        reviewing: Callable[[int], None] = lambda _n: None,
    ) -> RunLoop:
        """The callbacks get the number of the call, from 1."""
        answers: list[Path] = []
        for ticket in ids:
            answers += [author(self.transcripts, GOOD)] if cases else []
            answers.append(self.transcripts.implement({f"{ticket.lower()}.py": "x = 1\n"}))
        self.implementer = FakeRunner(answers)
        reviewer = FakeRunner(
            [self.transcripts.review("approve", file=f"{ticket.lower()}.py") for ticket in ids]
        )

        def before_implementer(_policy: AgentPolicy) -> None:
            implementing(len(self.implementer.calls) + 1)

        def before_reviewer(_policy: AgentPolicy) -> None:
            reviewing(len(reviewer.calls) + 1)

        self.loop, _ = self.make_loop(
            Hooked(self.implementer, before_implementer),
            Hooked(reviewer, before_reviewer),
            integrator=integrator or Delivery(clock=self.clock),
        )
        return self.loop

    def start(self, mode: str = "next") -> None:
        self.loop.start("demo", mode)  # type: ignore[arg-type]
        self.loop.wait("demo", 60)

    def fire(self, wait: timedelta) -> None:
        """The next try comes ``wait`` after the last one, and not before."""
        self.clock.advance(wait - timedelta(seconds=1))
        assert self.loop.timer.check() == []
        self.clock.advance(timedelta(seconds=1))
        assert self.loop.timer.check() == ["demo"]
        self.loop.wait("demo", 60)

    @property
    def log(self) -> RunLog:
        return self.registry.get("demo").run_log

    @property
    def run(self) -> Run:
        return self.log.list_runs()[0]

    def wait_left(self) -> timedelta:
        due = self.loop.timer.due_at("demo")
        assert due is not None
        return due - self.clock.now

    def status(self, ticket: str = "T01") -> str:
        return load_ticket("demo", ticket, projects_dir=self.projects_dir).meta.status

    def attempts(self) -> list[tuple[str, str, str]]:
        return [
            (run.ticket_id, attempt.kind.value, attempt.status.value)
            for run in reversed(self.log.list_runs())
            for attempt in self.log.list_attempts(run.id)
        ]

    def paused(self, tries: int = 1, host: str = "github.com") -> None:
        reason = self.run.reason or ""
        assert self.run.status is RunStatus.PAUSED, reason
        assert reason.startswith(f"no connection to {host} since ")
        assert reason.endswith(f"; try {tries}")
        assert self.status(self.run.ticket_id) == "running"

    def delivered(self, *ids: str) -> None:
        """Each ticket once, here and on GitHub, with one attempt that was approved."""
        assert self.run.status is RunStatus.DONE, self.run.reason
        assert [self.status(ticket) for ticket in ids] == ["done"] * len(ids)
        assert git(self.repo, "rev-parse", "main") == git(self.bare, "rev-parse", "main")
        merged = [
            line
            for line in git(self.bare, "log", "--format=%s", "main").splitlines()
            if line.startswith("T0")
        ]
        assert merged == [f"{ticket}: Say hello {ticket}" for ticket in reversed(ids)]
        assert git(self.bare, "tag", "--list").splitlines() == [f"ticket/{n}" for n in ids]
        assert self.attempts() == [(ticket, "initial", "approved") for ticket in ids]


@pytest.fixture
def world(
    repo: Path,
    project: Path,
    projects_dir: Path,
    network: Network,
    registry: RunRegistry,
    transcripts: Transcripts,
    clock: ManualClock,
    make_loop: LoopFactory,
) -> World:
    return World(repo, project, projects_dir, network, registry, transcripts, clock, make_loop)


def checkpoint(world: World, state: str, number: int = 1) -> Delivery:
    """The network goes when an integration reaches ``state`` for the ``number``-th time."""
    seen: list[str] = []

    def reached(name: str) -> None:
        if name == state:
            seen.append(name)
            if len(seen) == number:
                world.down()

    return Delivery(clock=world.clock, checkpoint=reached)


@PLANS
@pytest.mark.parametrize("moment", ["start", "cases", "cases written", "fetch", "push"])
def test_an_unattended_run_survives_an_outage_at_every_moment(
    world: World, moment: str, plan: str
) -> None:
    cases = moment.startswith("cases")
    world.setup(plan, cases=cases, unattended=True)
    # T01 is done when the network goes: at its last step for what comes before T02's agent.
    if moment in ("start", "cases"):
        world.agents(*IDS, cases=cases, integrator=checkpoint(world, "tagged"))
    elif moment == "cases written":
        world.agents(*IDS, cases=True, implementing=lambda n: world.down() if n == 3 else None)
    elif moment == "fetch":
        world.agents(*IDS, reviewing=lambda n: world.down() if n == 2 else None)
    else:
        world.agents(*IDS, integrator=checkpoint(world, "committed", 2))
    world.start("all")
    if (moment, plan) == ("start", "machine"):  # nothing asks the remote before the merge
        assert world.attempts()[-1] == ("T02", "initial", "approved")
    assert world.run.ticket_id == "T02"
    world.paused()
    assert world.wait_left() == MINUTE
    calls = len(world.implementer.calls)
    world.fire(MINUTE)
    world.paused(2)
    assert len(world.implementer.calls) == calls
    world.up()
    world.fire(5 * MINUTE)
    world.delivered(*IDS)
    assert len(world.implementer.calls) == (6 if cases else 3)
    assert not list(world.workspace.glob(".spoolhq/cases/*"))


def test_the_waits_and_a_count_that_starts_anew(world: World) -> None:
    world.setup(unattended=True)
    down = checkpoint(world, "committed", 2)
    world.agents("T01", "T02", "T03", integrator=down, reviewing=lambda n: n > 1 or world.down())
    world.start("all")
    for tries, minutes in enumerate((1, 5, 15, 30, 30), start=1):
        world.paused(tries)
        assert world.wait_left() == minutes * MINUTE
        world.fire(minutes * MINUTE)
    world.up()
    world.fire(30 * MINUTE)
    assert (world.status("T01"), world.run.ticket_id) == ("done", "T02")
    world.paused()
    assert world.wait_left() == MINUTE
    said = [
        event.payload["outage"]
        for event in world.log.events_since(0, limit=10_000)
        if event.kind is EventKind.LOG and "outage" in event.payload
    ]
    assert [one and one["tries"] for one in said] == [1, 2, 3, 4, 5, 6, None, 1]
    assert {one["since"] for one in said[:6]} == {"2026-10-18T09:00:00+00:00"}


@pytest.mark.parametrize("moment", ["merge", "start"])
def test_the_26th_failed_try_blocks_whatever_the_clock_says(world: World, moment: str) -> None:
    if moment == "merge":
        world.setup()
        world.agents("T01", reviewing=lambda _n: world.down())
        world.start()
    else:
        world.setup("repository")
        world.agents(*IDS, integrator=checkpoint(world, "tagged"))
        world.start("all")
    world.paused()
    for tries in range(2, 26):
        world.clock.advance(timedelta(days=3) if tries == 3 else world.wait_left())
        assert world.loop.timer.check() == ["demo"]
        world.loop.wait("demo", 60)
        world.paused(tries)
    world.fire(30 * MINUTE)
    ticket = world.run.ticket_id
    assert world.run.status is RunStatus.BLOCKED and world.status(ticket) == "blocked"
    assert f"cannot fetch main from {GITHUB_URL}: git fetch failed" in (world.run.reason or "")
    assert not world.loop.active("demo")
    world.up()
    world.agents("T02", "T03") if moment == "start" else world.agents("T01")
    world.loop.unblock("demo", ticket, "the network is back")
    world.loop.wait("demo", 60)
    assert world.status(ticket) == "done"


@pytest.mark.parametrize("moment", ["merge", "start"])
def test_a_restart_keeps_the_time_and_the_count(world: World, moment: str) -> None:
    world.setup("repository", unattended=True)
    at = {"merge": "committed", "start": "tagged"}[moment]
    first = world.agents("T01", integrator=checkpoint(world, at))
    world.start("all")
    world.paused()
    due = first.timer.due_at("demo")
    first.close()
    world.paused()
    world.agents("T02", "T03")
    restore_paused(world.loop)
    assert world.loop.timer.due_at("demo") == due
    world.fire(MINUTE)
    world.paused(2)
    world.up()
    world.fire(5 * MINUTE)
    world.delivered(*IDS)


@PLANS
def test_resume_tries_at_once(world: World, plan: str) -> None:
    world.setup(plan, cases=plan == "machine")
    if plan == "repository":
        world.agents(*IDS, integrator=checkpoint(world, "tagged"))
    else:
        world.agents("T01", cases=True, implementing=lambda n: n > 1 or world.down())
    world.start("all" if plan == "repository" else "next")
    world.paused()
    world.loop.resume("demo")
    world.loop.wait("demo", 60)
    world.paused(2)
    assert world.wait_left() == 5 * MINUTE
    world.up()
    world.loop.resume("demo")
    world.loop.wait("demo", 60)
    world.delivered(*(IDS if plan == "repository" else ("T01",)))


@pytest.mark.parametrize("moment", ["fetch", "push"])
def test_a_network_that_is_just_back_needs_no_pause(world: World, moment: str) -> None:
    world.setup()
    down = checkpoint(world, "committed") if moment == "push" else None
    world.agents(
        "T01", integrator=down, reviewing=lambda _n: world.down() if moment == "fetch" else None
    )
    handle = world.network.handle

    def answer(request: httpx.Request) -> httpx.Response:
        world.up()
        return handle(request)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(outage, "transport", httpx.MockTransport(answer))
        world.start()
    world.delivered("T01")
    assert len(world.network.asked) == 1
    phases = [e.payload for e in world.log.events_since(0) if e.kind is EventKind.RUN_PHASE]
    assert "paused" not in {phase["phase"] for phase in phases}


def test_without_permission_the_ticket_blocks_after_one_more_try(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.setup()
    world.network.status = 401
    fetches: list[str] = []
    real = own.fetch

    def fetch(repo: Path, url: str, branch: str) -> str:
        fetches.append(url)
        return real(repo, url, branch)

    monkeypatch.setattr(own, "fetch", fetch)

    def refused(_n: int) -> None:
        world.bare.rename(world.bare.with_name("away.git"))

    world.agents("T01", reviewing=refused)
    world.start()
    assert (world.run.status, world.status()) == (RunStatus.BLOCKED, "blocked")
    assert (world.run.reason or "").startswith(f"cannot fetch main from {GITHUB_URL}: git fetch")
    assert (len(fetches), len(world.network.asked)) == (2, 1)


@pytest.mark.parametrize("why", ["GH006: Protected branch update failed", "not today"])
def test_a_push_that_github_refuses_is_never_asked_about(world: World, why: str) -> None:
    world.setup()
    write_hook(world.bare, "pre-receive", f'echo "error: {why}" >&2\nexit 1')
    world.agents("T01", reviewing=lambda _n: setattr(world.network, "away", True))
    world.start()
    assert (world.run.status, world.status()) == (RunStatus.BLOCKED, "blocked")
    assert world.network.asked == []


# A push whose answer is lost ----------------------------------------------------------


def losing(world: World, away: bool) -> Callable[..., PushResult]:
    """The first push arrives, but git reports an error."""
    lost: list[bool] = []

    def push(repo: Path, url: str, commit: str, ref: str) -> PushResult:
        result = real_push(repo, url, commit, ref)
        if not lost:
            lost.append(True)
            if away:
                world.down()
            raise RemoteError("git push failed (exit 1): the remote end hung up")
        return result

    return push


@PLANS
@pytest.mark.parametrize("away", [True, False], ids=["away", "back at once"])
def test_a_push_that_arrived_is_one_finished_ticket(
    world: World, plan: str, away: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.setup(plan)
    monkeypatch.setattr(delivery, "push", losing(world, away))
    world.agents("T01")
    world.start()
    if away:
        world.paused()
        world.up()
        world.fire(MINUTE)
    world.delivered("T01")


def test_cases_that_arrived_are_written_once(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.setup(cases=True)
    monkeypatch.setattr(own, "push", losing(world, away=True))
    world.agents("T01", cases=True)
    world.start()
    world.paused()
    world.up()
    world.fire(MINUTE)
    world.delivered("T01")
    assert git(world.bare, "log", "--format=%s", "main").count("acceptance cases") == 1


class Api(FakeGitHub):
    """GitHub's API, which can be away like the rest."""

    def __init__(self, world: World) -> None:
        super().__init__(world.bare)
        self.world = world

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.world.network.away:
            raise httpx.ConnectError("no route to host", request=request)
        return super().handle(request)


@pytest.fixture
def review_required(world: World, projects_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Api:
    monkeypatch.setenv("SPOOLHQ_GITHUB_TOKEN", TOKEN)
    path = next((world.workspace / "tickets").glob("T01*.md"))
    text = path.read_text(encoding="utf-8").replace("---\n\n", "review_required: true\n---\n\n", 1)
    path.write_text(text, encoding="utf-8", newline="\n")
    world.setup()
    return Api(world)


def opened(world: World, api: Api) -> None:
    """One pull request for the branch as it is on GitHub, and nothing on main."""
    assert (world.run.status, world.run.pr_number) == (RunStatus.AWAITING_APPROVAL, 1)
    assert api.pulls[1]["head"]["sha"] == git(world.bare, "rev-parse", BRANCH)
    assert git(world.bare, "rev-list", "--count", f"main..{BRANCH}") == "1"
    assert world.attempts() == [("T01", "initial", "approved")]


@pytest.mark.parametrize("moment", ["the push arrived", "between the push and the API"])
def test_a_pull_request_after_an_outage(
    world: World, review_required: Api, moment: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = review_required
    made = Delivery(clock=world.clock, github=api.client)
    host = "github.com"
    if moment == "the push arrived":
        monkeypatch.setattr(delivery, "push", losing(world, away=True))
    else:
        host = "api.github.com"
        made.checkpoint = lambda state: world.down() if state == "pushed" else None
    world.agents("T01", integrator=made)
    world.start()
    world.paused(host=host)
    made.checkpoint = None
    world.clock.advance(MINUTE)  # the next commit is another one
    world.up()
    assert world.loop.timer.check() == ["demo"]
    world.loop.wait("demo", 60)
    opened(world, api)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_githubs_api_that_is_down_counts_on(
    world: World, review_required: Api, status: int
) -> None:
    """A fetch that works says nothing about the API, so the waits get longer."""
    api = review_required
    api.fail = [httpx.Response(status), httpx.Response(status)]
    world.agents("T01", integrator=Delivery(clock=world.clock, github=api.client))
    world.start()
    world.paused(host="api.github.com")
    world.fire(MINUTE)
    world.paused(2, host="api.github.com")
    world.fire(5 * MINUTE)
    opened(world, api)
    assert world.network.asked == []


def test_requested_changes_reach_the_pull_request_after_an_outage(
    world: World, review_required: Api
) -> None:
    api = review_required
    script = world.transcripts
    implementer = FakeRunner([script.implement(), script.implement({"t01.py": "y = 2\n"})])
    reviews = FakeRunner([script.review("approve"), script.review("approve")])

    def second(_policy: AgentPolicy) -> None:
        if len(reviews.calls) == 1:
            world.down()

    world.loop, _ = world.make_loop(
        implementer,
        Hooked(reviews, second),
        integrator=Delivery(clock=world.clock, github=api.client),
    )
    world.start()
    first = git(world.bare, "rev-parse", BRANCH)
    api.request_changes(1, "Rename x.", [])
    GitHubPoller(world.loop, world.registry, github=api.client, clock=world.clock).sync("demo")
    world.loop.wait("demo", 60)
    world.paused()
    world.up()
    world.fire(MINUTE)
    assert world.run.reason == "T01 · PR #1 updated: https://github.com/acme/demo/pull/1"
    assert git(world.bare, "rev-parse", f"{BRANCH}^") == first
    assert world.attempts() == [("T01", "initial", "approved"), ("T01", "pr_changes", "approved")]


def test_someone_elses_commit_on_the_branch_is_kept(world: World, review_required: Api) -> None:
    api = review_required
    api.fail = [httpx.Response(503)]
    world.agents("T01", integrator=Delivery(clock=world.clock, github=api.client))
    world.start()
    tree = git(world.bare, "rev-parse", f"{BRANCH}^{{tree}}")
    theirs = git(world.bare, *AUTHOR, "commit-tree", tree, "-p", BRANCH, "-m", "theirs")
    git(world.bare, "update-ref", f"refs/heads/{BRANCH}", theirs)
    world.fire(MINUTE)
    assert world.run.status is RunStatus.BLOCKED
    assert "has other commits; delete it there" in (world.run.reason or "")
    assert git(world.bare, "rev-parse", BRANCH) == theirs


AUTHOR = ("-c", "user.name=Mate", "-c", "user.email=mate@example.invalid")


# An agent that loses its provider -----------------------------------------------------


def with_provider(monkeypatch: pytest.MonkeyPatch, url: str = "https://model.example/v1") -> None:
    monkeypatch.setattr(outage, "provider_url", lambda _runner: url)


def failed(transcripts: Transcripts, role: str) -> Path:
    """An agent of ``role`` that ends with an error of its own."""
    tools = INIT_TOOLS if role == "implementer" else REVIEW_TOOLS
    result = _result("", 0, "error_during_execution", errors=["API Error: Connection error"])
    return transcripts._write([_init(tools), result])


def lost(world: World, role: str, outcome: str = "error") -> RunLoop:
    """Every agent works but the first of ``role``, which ends with ``outcome``."""
    script = world.transcripts
    good, approve = script.implement(), script.review("approve")
    broken = script.implement(outcome=outcome) if outcome != "error" else failed(script, role)
    if role == "implementer":
        world.implementer, reviewer = FakeRunner([broken, good]), FakeRunner([approve])
    else:
        world.implementer, reviewer = FakeRunner([good, good]), FakeRunner([broken, approve])
    world.loop, _ = world.make_loop(world.implementer, reviewer)
    return world.loop


@pytest.mark.parametrize("role", ["implementer", "reviewer"])
def test_an_agent_that_loses_its_provider_uses_no_attempt(
    world: World, role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_provider(monkeypatch)
    lost(world, role)
    world.network.away = True
    world.start()
    world.paused(host="model.example")
    assert world.wait_left() == MINUTE
    assert world.attempts() == [("T01", "initial", "interrupted")]
    world.network.away = False
    world.fire(MINUTE)
    assert world.run.status is RunStatus.DONE, world.run.reason
    assert world.attempts() == [
        ("T01", "initial", "interrupted"),
        ("T01", "initial", "approved"),
    ]


@pytest.mark.parametrize("role", ["implementer", "reviewer"])
@pytest.mark.parametrize("why", ["reachable", "this machine", "policy"])
def test_any_other_error_of_an_agent_blocks(
    world: World, role: str, why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_provider(monkeypatch, "http://127.0.0.1:1/v1" if why == "this machine" else "https://m.x")
    lost(world, role, "policy_violation" if why == "policy" else "error")
    world.network.away = why != "reachable"
    world.start()
    assert (world.run.status, world.status()) == (RunStatus.BLOCKED, "blocked")
    assert (world.run.reason or "").startswith(f"{role} error: ")
    assert world.attempts() == [("T01", "initial", "error")]
    assert len(world.network.asked) == (why == "reachable")


def test_the_writer_of_cases_loses_its_provider(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GitHub answers all the time, and the waits get longer all the same."""
    with_provider(monkeypatch)
    world.setup(cases=True)
    broken = [failed(world.transcripts, "planner") for _ in range(2)]
    world.agents("T01", cases=True)
    world.implementer.transcripts = (*broken, *world.implementer.transcripts)
    world.network.away = True
    world.start()
    world.paused(host="model.example")
    world.fire(MINUTE)
    world.paused(2, host="model.example")
    assert world.wait_left() == 5 * MINUTE
    world.network.away = False
    world.fire(5 * MINUTE)
    world.delivered("T01")


@pytest.mark.parametrize("away", [True, False])
def test_a_role_that_cannot_be_checked_without_a_network(
    world: World, away: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The scheduled resume waits for the network; without an outage it waits for a person."""
    world.setup()
    world.agents("T01", reviewing=lambda _n: world.down())
    world.start()
    world.paused()
    if not away:
        world.up()
    with monkeypatch.context() as patched:
        patched.setattr(roles, "_role_problem", lambda *_args: "the implementer can't run: x")
        with pytest.raises(RunLoopError, match="the implementer can't run"):
            world.loop.resume("demo")
        world.fire(MINUTE)
    assert {request.url.host for request in world.network.asked} >= {"api.anthropic.com"}
    if not away:
        assert (world.run.status, world.run.reset_at) == (RunStatus.PAUSED, None)
        assert world.run.reason == "the implementer can't run: x"
        return
    world.paused(2, host="api.anthropic.com")
    world.up()
    world.fire(5 * MINUTE)
    world.delivered("T01")


def test_a_role_that_cannot_be_checked_before_the_next_ticket(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.setup(unattended=True)
    world.agents(*IDS, integrator=checkpoint(world, "tagged"))
    monkeypatch.setattr(
        roles, "_role_problem", lambda *_args: "it can't run" if world.network.away else None
    )
    world.start("all")
    assert world.run.ticket_id == "T02"
    world.paused(host="api.anthropic.com")
    world.up()
    world.fire(MINUTE)
    world.delivered(*IDS)


# Started by a person, and stopped by one ----------------------------------------------


@PLANS
@pytest.mark.parametrize("how", ["next", "all", "ticket", "unblock", "queue"])
def test_a_start_by_hand_without_a_network_changes_nothing(
    world: World, plan: str, how: str
) -> None:
    world.setup(plan)
    if how in ("unblock", "queue"):
        world.agents("T01")
        world.implementer.transcripts = (world.transcripts.implement(outcome="error"),)
        world.start()
        assert world.status() == "blocked"
    world.agents("T01")
    calls: dict[str, Callable[[], object]] = {
        "next": lambda: world.loop.start("demo"),
        "all": lambda: world.loop.start("demo", "all"),
        "ticket": lambda: world.loop.start("demo", ticket_id="T02"),
        "unblock": lambda: world.loop.unblock("demo", "T01", "again"),
        "queue": lambda: unblock_several(world.loop, "demo", ["T01"], "again"),
    }
    world.down()
    runs, events = world.log.list_runs(), world.log.events_since(0, limit=10_000)
    before = snapshot(world.workspace, world.repo)
    with pytest.raises(RunLoopError) as refused:
        calls[how]()
    assert str(refused.value) == AWAY
    assert not world.loop.active("demo")
    assert (world.log.list_runs(), world.log.events_since(0, limit=10_000)) == (runs, events)
    assert snapshot(world.workspace, world.repo) == before
    world.up()
    calls[how]()
    world.loop.wait("demo", 60)


@pytest.mark.parametrize("moment", ["merge", "start"])
def test_cancel_pause_and_shutdown_during_the_pause(world: World, moment: str) -> None:
    world.setup("repository")
    at, ids = ("committed", ("T01",)) if moment == "merge" else ("tagged", ("T01", "T02"))
    world.agents(*ids, integrator=checkpoint(world, at))
    world.start("next" if moment == "merge" else "all")
    world.paused()
    ticket = world.run.ticket_id
    with pytest.raises(RunLoopError, match="is already paused"):
        world.loop.pause("demo")
    world.loop.close()
    world.paused()
    world.agents(ticket)
    restore_paused(world.loop)
    assert world.loop.cancel("demo").status is RunStatus.CANCELLED
    assert world.status(ticket) == "ready"
    assert world.loop.timer.due_at("demo") is None and not world.loop.active("demo")
    world.up()
    world.loop.start("demo", ticket_id=ticket)
    world.loop.wait("demo", 60)
    assert world.status(ticket) == "done"


@pytest.mark.parametrize("request_", ["pause", "cancel"])
def test_what_a_person_asked_for_before_the_pause_wins(world: World, request_: str) -> None:
    world.setup(cases=True)

    def asked(_n: int) -> None:
        world.down()
        getattr(world.loop, request_)("demo")

    world.agents("T01", cases=True, implementing=asked)
    world.start()
    if request_ == "cancel":
        assert (world.run.status, world.status()) == (RunStatus.CANCELLED, "ready")
        return
    assert (world.run.status, world.run.reason) == (RunStatus.PAUSED, "paused by the user")
    assert world.run.reset_at is None and world.loop.timer.due_at("demo") is None

"""Description jobs on the daemon: the job's life and its ``describe`` run, the refusals, and
that nothing in the repository changes and no agent gets the text before it is confirmed."""

import json
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from spoolhq.devtools.fake_runner import SCENARIOS_DIR, fill_drafts
from spoolhq.services.agents import AgentRunner, FakeRunner
from spoolhq.services.planner import PlannerError, add_feature, generate_plan
from spoolhq.services.planner.describe import NO_DESCRIPTION
from spoolhq.services.projects import (
    confirm_context,
    context_status,
    load_project,
    open_plan,
    save_project,
    save_spec,
    spec_text,
)
from spoolhq.services.projects.context_state import DESCRIBED
from spoolhq.services.runloop import (
    AgentNotReadyError,
    DescribeJobs,
    DraftJobs,
    NotFoundError,
    PlanJobs,
    RunActiveError,
    RunLoop,
    RunLoopError,
)
from spoolhq.services.runloop.acceptance import _spec
from spoolhq.services.runloop.describing import DIRTY, KEPT
from spoolhq.services.runs import AttemptKind, EventKind, RunKind, RunRegistry, RunStatus, page_runs
from tests.conftest import (
    DASHBOARD_PLAN,
    FakeGraphify,
    commit_file,
    plan_transcript,
    run_git,
)
from tests.repo_plan import snapshot
from tests.services.runloop.test_drafting import NotReady

FEATURE = {"name": "Greet", "what": "It says hello.", "files": ["app.py"]}
ANSWER: dict[str, Any] = {
    "summary": "An app that greets.",
    "features": [FEATURE],
    "structure": [],
    "data": None,
    "outside": [],
    "unconfirmed": [{"claim": "It says goodbye", "source": "README.md", "why": "No code"}],
}
TOLD = "An app that greets."


def said(path: Path, answer: dict[str, Any] | None = None) -> Path:
    text = f"<description>{json.dumps(answer or ANSWER)}</description>"
    return plan_transcript(path, text)


class World:
    """``demo`` with code, without a spec, and the jobs of a daemon."""

    def __init__(
        self, workspace: Path, repo: Path, home: Path, registry: RunRegistry, tmp_path: Path
    ) -> None:
        self.workspace, self.repo, self.home = workspace, repo, home
        self.registry, self.tmp_path = registry, tmp_path
        self.projects_dir = workspace.parent
        self.answer = said(tmp_path / "answer.jsonl")
        folders = {"projects_dir": self.projects_dir, "home": home}
        self.loop = RunLoop(registry, worktrees_dir=tmp_path / "wt", **folders)
        planner = FakeRunner(DASHBOARD_PLAN, stall_s=60)
        self.plans = PlanJobs(registry, runner=planner, **folders)
        drafter = FakeRunner(SCENARIOS_DIR / "plan.jsonl", render=fill_drafts, stall_s=60)
        self.drafts = DraftJobs(
            registry, loop=self.loop, plans=self.plans, runner=drafter, **folders
        )

    def jobs(self, runner: AgentRunner | None = None) -> DescribeJobs:
        return DescribeJobs(
            self.registry,
            projects_dir=self.projects_dir,
            home=self.home,
            loop=self.loop,
            plans=self.plans,
            drafts=self.drafts,
            runner=runner or FakeRunner(self.answer),
        )

    def text(self) -> bytes:
        return (self.workspace / "CONTEXT.md").read_bytes()

    def state(self) -> object:
        """Everything of the repository, and what the user has of the project."""
        git = [
            run_git(self.repo, *args)
            for args in (("for-each-ref",), ("ls-files", "-s"), ("status", "--porcelain"))
        ]
        config = (self.repo / ".git" / "config").read_bytes()
        return snapshot(self.repo), git, config


@pytest.fixture
def world(run_project: Path, git_repo: Path, home: Path, tmp_path: Path) -> Iterator[World]:
    commit_file(git_repo, "app.py", "print('hello')\n", "code")
    commit_file(git_repo, "README.md", "It says goodbye.\n", "readme")
    registry = RunRegistry("test-instance")
    yield World(run_project, git_repo, home, registry, tmp_path)
    registry.close()


def test_a_job_writes_the_draft_and_nothing_in_the_repository(world: World) -> None:
    before, was = world.state(), world.text()
    jobs = world.jobs()
    started = jobs.start("demo")
    assert started.state == "running"
    done = jobs.wait("demo", 30)
    assert (done.state, done.error, done.step) == ("succeeded", None, "read")
    assert len(done.notes) == 1  # why there is no code map
    assert "code_map" in done.skipped and "read" not in done.skipped
    assert world.state() == before and world.text() != was
    text = world.text().decode("utf-8")
    assert TOLD in text and "- test: `" in text  # the command comes from the settings
    status = context_status("demo", projects_dir=world.projects_dir)
    assert (status.state, status.commit) == (
        "unconfirmed",
        run_git(world.repo, "rev-parse", "HEAD").strip(),
    )
    assert [claim.claim for claim in status.unconfirmed] == ["It says goodbye"]

    run_log = world.registry.get("demo").run_log
    run = run_log.get_run(done.run_id)
    assert (run.kind, run.ticket_id, run.status, run.reason) == (
        RunKind.DESCRIBE,
        "describe",
        RunStatus.DONE,
        "1 feature described",
    )
    [attempt] = run_log.list_attempts(run.id)
    assert attempt.kind is AttemptKind.DESCRIBE
    assert (world.workspace / attempt.dir / "transcript.jsonl").is_file()
    assert run_log.run_usage(run.id).input_tokens == 1000
    assert page_runs(run_log, None, 50, RunKind.TICKET).runs == []


def test_no_agent_gets_the_text_before_it_is_confirmed(world: World) -> None:
    jobs = world.jobs()
    jobs.start("demo")
    jobs.wait("demo", 30)
    folder = world.projects_dir

    def drafted_with() -> str:
        runner = FakeRunner(SCENARIOS_DIR / "plan.jsonl", render=fill_drafts)
        drafts = DraftJobs(
            world.registry,
            projects_dir=folder,
            home=world.home,
            loop=world.loop,
            plans=world.plans,
            runner=runner,
        )
        drafts.wait("demo", drafts.start("demo", "add an export").id, 30)
        return runner.calls[0][0]

    # ``spec_text`` serves the implementer, the reviewer, the resolver and the stack choice,
    # ``_spec`` the acceptance cases.
    assert spec_text("demo", projects_dir=folder) is None
    assert _spec(world.workspace) is None
    assert TOLD not in drafted_with()
    with pytest.raises(PlannerError, match="says what the project does today"):
        generate_plan(
            "demo",
            FakeRunner(DASHBOARD_PLAN),
            projects_dir=folder,
            home=world.home,
            cancel=threading.Event(),
        )

    confirm_context("demo", projects_dir=folder)
    assert TOLD in (spec_text("demo", projects_dir=folder) or "")
    assert TOLD in (_spec(world.workspace) or "")
    assert TOLD in drafted_with()
    with pytest.raises(RunLoopError, match=DESCRIBED):
        world.plans.start("demo")


def test_the_steps_with_a_code_map(
    world: World, fake_graphify: FakeGraphify, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[str] = []
    jobs = world.jobs()
    enter = jobs._step

    def seen(work: Any, step: Any) -> None:
        steps.append(step)
        enter(work, step)

    monkeypatch.setattr(jobs, "_step", seen)
    runner = jobs.runner
    assert isinstance(runner, FakeRunner)
    assert jobs.start("demo").step == "graphify"
    assert jobs.wait("demo", 30).notes == []
    assert steps == ["code_map", "read"] and jobs.wait("demo", 30).skipped == []
    assert "<code_map>\n" in runner.calls[0][0]


def test_a_draft_without_a_code_map_skips_its_steps(world: World) -> None:
    settings = load_project("demo", projects_dir=world.projects_dir)
    settings.context.code_map_chars = 0
    save_project(settings, projects_dir=world.projects_dir)
    jobs = world.jobs()
    assert jobs.start("demo").step == "read"
    assert jobs.wait("demo", 30).skipped == ["graphify", "code_map"]


def test_what_was_shortened_is_kept_beside_the_draft(world: World) -> None:
    what = f"First {'a' * 100}. Second {'b' * 300}."
    features = [{**FEATURE, "name": f"F{n}", "what": what} for n in range(40)]
    answer = said(world.tmp_path / "long.jsonl", {**ANSWER, "features": features})
    settings = load_project("demo", projects_dir=world.projects_dir)
    settings.commands.test = "t" * 16_000
    save_project(settings, projects_dir=world.projects_dir)
    jobs = world.jobs(FakeRunner(answer))
    jobs.start("demo")
    done = jobs.wait("demo", 30)
    status = context_status("demo", projects_dir=world.projects_dir)
    assert [f.name for f in (*status.shortened, *status.left_out)] == [f"F{n}" for n in range(40)]
    assert {f.what for f in (*status.shortened, *status.left_out)} == {what}
    count = len(status.left_out)
    assert count and f"The text is full. Left out: {count} features" in done.notes


def test_a_left_out_structure_is_named_in_the_note(world: World) -> None:
    structure = [{"path": "app.py", "what": "Everything"}]
    answer = said(world.tmp_path / "built.jsonl", {**ANSWER, "structure": structure})
    settings = load_project("demo", projects_dir=world.projects_dir)
    settings.commands.test = "t" * 19_830
    save_project(settings, projects_dir=world.projects_dir)
    jobs = world.jobs(FakeRunner(answer))
    jobs.start("demo")
    notes = jobs.wait("demo", 30).notes
    assert 'The text is full. Left out: "How it is built"' in notes


def step_events(world: World, run_id: int) -> list[tuple[str, str]]:
    events = world.registry.get("demo").run_log.events_since(0, run_id)
    return [(e.payload["step"], e.payload["state"]) for e in events if e.kind is EventKind.STEP]


def test_the_run_keeps_its_steps_for_a_replay(world: World, fake_graphify: FakeGraphify) -> None:
    jobs = world.jobs()
    jobs.start("demo")
    assert step_events(world, jobs.wait("demo", 30).run_id) == [
        ("graphify", "running"),
        ("graphify", "passed"),
        ("code_map", "running"),
        ("code_map", "passed"),
        ("read", "running"),
        ("read", "passed"),
    ]


def test_a_failed_reading_is_a_failed_step(world: World) -> None:
    settings = load_project("demo", projects_dir=world.projects_dir)
    settings.context.code_map_chars = 0
    save_project(settings, projects_dir=world.projects_dir)
    jobs = world.jobs(FakeRunner(plan_transcript(world.tmp_path / "bad.jsonl", "no block")))
    jobs.start("demo")
    done = jobs.wait("demo", 30)
    assert done.state == "failed"
    assert step_events(world, done.run_id) == [
        ("graphify", "skipped"),
        ("code_map", "skipped"),
        ("read", "running"),
        ("read", "failed"),
    ]


def test_uncommitted_changes_only_give_a_note(world: World) -> None:
    (world.repo / "app.py").write_bytes(b"print('hi')\n")
    before = world.state()
    jobs = world.jobs()
    jobs.start("demo")
    done = jobs.wait("demo", 30)
    assert done.state == "succeeded" and DIRTY in done.notes
    assert world.state() == before


def test_an_unreadable_answer_fails_and_leaves_the_text(world: World) -> None:
    save_spec("demo", "", projects_dir=world.projects_dir)
    runner = FakeRunner([plan_transcript(world.tmp_path / f"{n}.jsonl", "sorry") for n in (1, 2)])
    jobs = world.jobs(runner)
    jobs.start("demo")
    done = jobs.wait("demo", 30)
    assert (done.state, done.error, len(runner.calls)) == ("failed", NO_DESCRIPTION, 2)
    assert world.text() == b""
    run = world.registry.get("demo").run_log.get_run(done.run_id)
    assert (run.status, run.reason) == (RunStatus.BLOCKED, NO_DESCRIPTION)


@pytest.mark.parametrize(
    ("message", "error"),
    [
        ({"type": "result", "subtype": "error_during_execution", "is_error": True}, "error"),
        (
            {
                "type": "result",
                "subtype": "success",
                "is_error": True,
                "result": "Claude AI usage limit reached|1700000000",
            },
            "limit",
        ),
    ],
)
def test_an_agent_that_fails(world: World, message: dict[str, Any], error: str) -> None:
    lines = world.answer.read_text(encoding="utf-8").splitlines()
    ended = {"num_turns": 1, "usage": {}, "permission_denials": [], **message}
    world.answer.write_text("\n".join([*lines[:-1], json.dumps(ended)]), encoding="utf-8")
    was = world.text()
    jobs = world.jobs()
    jobs.start("demo")
    done = jobs.wait("demo", 30)
    assert done.state == "failed" and error in (done.error or "")
    assert world.text() == was


def test_a_crash_is_an_error_of_the_job(world: World) -> None:
    jobs = world.jobs(FakeRunner([]))
    jobs.start("demo")
    done = jobs.wait("demo", 30)
    assert done.state == "failed" and "internal error" in (done.error or "")
    assert not jobs.describing("demo")


def test_what_the_user_wrote_meanwhile_stays(world: World) -> None:
    def write(prompt: str, transcript: str) -> str:
        save_spec("demo", "# Mine\n", projects_dir=world.projects_dir)
        return transcript

    jobs = world.jobs(FakeRunner(world.answer, render=write))
    jobs.start("demo")
    done = jobs.wait("demo", 30)
    assert (done.state, done.kept) == ("succeeded", True) and KEPT in done.notes
    assert world.text() == b"# Mine\n"
    assert not context_status("demo", projects_dir=world.projects_dir).described


def test_cancel_while_the_agent_reads(world: World) -> None:
    was = world.text()
    jobs = world.jobs(FakeRunner(world.answer, stall_s=60))
    jobs.start("demo")
    assert jobs.describing("demo")
    done = jobs.cancel("demo")
    assert (done.state, done.error) == ("cancelled", None)
    assert world.text() == was
    run = world.registry.get("demo").run_log.get_run(done.run_id)
    assert run.status is RunStatus.CANCELLED
    assert jobs.cancel("demo").state == "cancelled"  # once more changes nothing


@pytest.mark.parametrize("step", ["graphify", "code_map"])
def test_cancel_before_the_agent(world: World, monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    reached = threading.Event()

    def mapping(*_: Any, say: Callable[[str], None], cancel: threading.Event, **__: Any) -> None:
        say("mapping the code" if step == "code_map" else "getting Graphify once")
        reached.set()
        assert cancel.wait(30)

    monkeypatch.setattr("spoolhq.services.runloop.describing.folder_code_map", mapping)
    runner = FakeRunner(world.answer)
    jobs = world.jobs(runner)
    jobs.start("demo")
    assert reached.wait(30)
    found = jobs.latest("demo")
    assert found is not None and found.step == step
    assert jobs.cancel("demo").state == "cancelled"
    assert runner.calls == []


def test_a_daemon_that_stops_cancels_it(world: World) -> None:
    jobs = world.jobs(FakeRunner(world.answer, stall_s=60))
    jobs.start("demo")
    jobs.close()
    found = jobs.latest("demo")
    assert found is not None and found.state == "cancelled"


def test_two_starts_at_once(world: World) -> None:
    jobs = world.jobs(FakeRunner(world.answer, stall_s=60))
    ready = threading.Barrier(2)
    results: list[object] = []

    def start() -> None:
        ready.wait()
        try:
            results.append(jobs.start("demo").run_id)
        except RunActiveError as exc:
            results.append(str(exc))

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    jobs.close()
    assert sorted(type(result).__name__ for result in results) == ["int", "str"]
    assert "'demo' is being described already" in results


def test_every_refusal(world: World) -> None:
    jobs = world.jobs()
    with pytest.raises(NotFoundError):
        jobs.start("nope")
    with pytest.raises(NotFoundError):
        jobs.cancel("demo")
    with pytest.raises(AgentNotReadyError, match="describe the project: not logged in"):
        world.jobs(NotReady(world.answer)).start("demo")

    save_spec("demo", "# Mine\n", projects_dir=world.projects_dir)
    with pytest.raises(RunLoopError, match="confirmed already"):
        jobs.start("demo")
    save_spec("demo", "", projects_dir=world.projects_dir)

    job = world.drafts.start("demo", "add an export")
    with pytest.raises(RunActiveError, match="tickets are being drafted"):
        jobs.start("demo")
    world.drafts.cancel("demo", job.id)

    assert world.registry.hold("demo", "the plan is being moved")
    with pytest.raises(RunLoopError, match="the plan is being moved"):
        jobs.start("demo")
    world.registry.release("demo")
    assert jobs.latest("demo") is None


def test_refused_while_planning(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(world.plans, "planning", lambda project: True)
    with pytest.raises(RunActiveError, match="a plan is being generated"):
        world.jobs().start("demo")


def test_refused_while_a_run_is_going(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def busy(project: str) -> None:
        raise RunActiveError("T07 is running")

    monkeypatch.setattr(world.loop, "_check_free", busy)
    with pytest.raises(RunActiveError, match="T07 is running"):
        world.jobs().start("demo")


def test_no_command_of_the_project_runs(world: World) -> None:
    marker = world.tmp_path / "ran"
    settings = load_project("demo", projects_dir=world.projects_dir)
    settings.commands.install = settings.commands.test = f"touch {marker.as_posix()}"
    save_project(settings, projects_dir=world.projects_dir)
    jobs = world.jobs()
    jobs.start("demo")
    assert jobs.wait("demo", 30).state == "succeeded"
    assert not marker.exists()
    assert open_plan("demo", projects_dir=world.projects_dir).spec_unconfirmed


def test_no_feature_is_planned_while_the_project_is_described(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_feature("demo", "Goodbyes", "Say goodbye.", projects_dir=world.projects_dir)
    jobs = world.jobs()
    (world.workspace / "CONTEXT.md").write_text("# Greetings\n\nSay hello.\n", encoding="utf-8")
    monkeypatch.setattr(jobs, "describing", lambda _project: True)
    with pytest.raises(RunActiveError, match="^'demo' is being described$"):
        world.plans.start("demo", feature="F01")

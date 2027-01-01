"""A plan run in an empty project: the choice is its first step, and approval applies it."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentRunner, FakeRunner
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import DraftJobs, PlanJobs, RunLoop, RunLoopError
from spoolhq.services.runs import RunRegistry, RunStatus
from spoolhq.services.stack import STACK_FILE
from spoolhq.services.tickets import list_tickets
from tests.conftest import (
    DASHBOARD_PLAN,
    dashboard_without_commands,
    design_answer,
    new_stack_plan,
    plan_transcript,
    run_git,
    setup_transcript,
    stack_transcript,
    with_screens,
)


@pytest.fixture
def registry() -> Iterator[RunRegistry]:
    registry = RunRegistry("test-instance")
    yield registry
    registry.close()


def jobs(registry: RunRegistry, projects_dir: Path, home: Path, runner: AgentRunner) -> PlanJobs:
    return PlanJobs(registry, projects_dir=projects_dir, home=home, runner=runner)


def steps(registry: RunRegistry, run_id: int) -> list[tuple[str, str, int, str | None]]:
    events = registry.get("demo").run_log.events_since(0, run_id)
    return [
        (e.payload["step"], e.payload["state"], e.payload["attempt"], e.payload.get("reused"))
        for e in events
        if e.kind == "step"
    ]


@pytest.mark.usefixtures("git_identity")
def test_from_an_empty_project_to_ready_tickets(
    empty_project: Path,
    git_repo: Path,
    projects_dir: Path,
    home: Path,
    registry: RunRegistry,
    tmp_path: Path,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.context.ui_spec = True
    save_project(settings, projects_dir=projects_dir)
    before = (empty_project / "project.yaml").read_bytes()
    bad = plan_transcript(tmp_path / "bad.jsonl", "nothing")
    good = stack_transcript(tmp_path / "good.jsonl")
    design = plan_transcript(tmp_path / "design.jsonl", design_answer())
    plan = dashboard_without_commands(tmp_path / "plan.jsonl")
    runner = FakeRunner([bad, good, design, plan, plan], render=with_screens)
    plans = jobs(registry, projects_dir, home, runner)
    run = plans.start("demo")
    plans.wait("demo", 30)

    done = registry.get("demo").run_log.get_run(run.id)
    assert done.status is RunStatus.DONE, done.reason
    assert steps(registry, run.id) == [
        ("stack", "running", 1, None),
        ("stack", "running", 2, None),
        ("stack", "passed", 2, None),
        ("code_map", "running", 1, None),
        ("code_map", "skipped", 1, None),
        ("ui_spec", "running", 1, None),
        ("ui_spec", "passed", 1, None),
        ("plan", "running", 1, None),
        ("plan", "passed", 1, None),
    ]
    usage = registry.get("demo").run_log.run_usage(run.id)
    assert usage.input_tokens == 3 * 1000 + 9200
    assert "This template isn't in the repository yet" in runner.calls[2][0]
    assert (empty_project / "project.yaml").read_bytes() == before
    assert run_git(git_repo, "status", "--porcelain") == ""

    again = plans.start("demo")
    plans.wait("demo", 30)
    assert steps(registry, again.id)[1] == ("stack", "skipped", 1, "unchanged, reused")
    assert len(runner.calls) == 5

    assert len(plans.approve("demo")) == 18
    tickets = list_tickets("demo", projects_dir=projects_dir).tickets
    assert {ticket.meta.status for ticket in tickets} == {"ready"}
    # The UI spec, then the template.
    assert run_git(git_repo, "rev-list", "--count", "main").strip() == "3"
    assert load_project("demo", projects_dir=projects_dir).commands.test is not None
    plans.close()


def test_none_fits_and_cancel(
    empty_project: Path, projects_dir: Path, home: Path, registry: RunRegistry, tmp_path: Path
) -> None:
    runner = FakeRunner(stack_transcript(tmp_path / "n.jsonl", None, "It needs Go"))
    plans = jobs(registry, projects_dir, home, runner)
    run = plans.start("demo")
    plans.wait("demo", 30)
    done = registry.get("demo").run_log.get_run(run.id)
    assert done.status is RunStatus.BLOCKED
    assert done.reason is not None and done.reason.startswith("No built-in template fits")
    assert [step[:2] for step in steps(registry, run.id)] == [
        ("stack", "running"),
        ("stack", "failed"),
    ]

    slow = jobs(registry, projects_dir, home, FakeRunner(runner.transcripts, stall_s=30))
    run = slow.start("demo")
    slow.cancel("demo")
    slow.wait("demo", 30)
    assert registry.get("demo").run_log.get_run(run.id).status is RunStatus.CANCELLED
    assert steps(registry, run.id)[-1][:2] == ("stack", "skipped")
    assert not (empty_project / STACK_FILE).exists()
    assert list((empty_project / "tickets").iterdir()) == []


def test_refusals_before_the_run(
    empty_project: Path,
    git_repo: Path,
    projects_dir: Path,
    home: Path,
    registry: RunRegistry,
    tmp_path: Path,
) -> None:
    runner = FakeRunner(DASHBOARD_PLAN)
    plans = jobs(registry, projects_dir, home, runner)
    loop = RunLoop(registry, projects_dir=projects_dir, worktrees_dir=tmp_path / "w", home=home)
    drafts = DraftJobs(
        registry, projects_dir=projects_dir, home=home, loop=loop, plans=plans, runner=runner
    )
    with pytest.raises(RunLoopError, match="Generate a plan first; it chooses the stack"):
        drafts.start("demo", "add a page")
    (git_repo / "app.py").write_text("", encoding="utf-8")
    run_git(git_repo, "add", "app.py")
    for start in (lambda: plans.start("demo"), lambda: drafts.start("demo", "add a page")):
        with pytest.raises(
            RunLoopError, match="SpoolHQ can't set up tests for this project itself"
        ):
            start()
    assert runner.calls == []


def test_existing_code_is_looked_at_first_and_the_design_run_hears_of_no_new_stack(
    code_project: Path, projects_dir: Path, home: Path, registry: RunRegistry, tmp_path: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.context.ui_spec = True
    save_project(settings, projects_dir=projects_dir)
    bad = plan_transcript(tmp_path / "bad.jsonl", "nothing")
    good = setup_transcript(tmp_path / "good.jsonl")
    design = plan_transcript(
        tmp_path / "design.jsonl",
        "<ui_spec>\n# UI spec\n\n## No UI\nA command line tool.\n</ui_spec>",
    )
    plan = plan_transcript(tmp_path / "plan.jsonl", new_stack_plan())
    runner = FakeRunner([bad, good, design, plan])
    plans = jobs(registry, projects_dir, home, runner)
    run = plans.start("demo")
    plans.wait("demo", 30)
    log = registry.get("demo").run_log
    assert log.get_run(run.id).status is RunStatus.DONE, log.get_run(run.id).reason
    assert steps(registry, run.id)[:3] == [
        ("setup", "running", 1, None),
        ("setup", "running", 2, None),
        ("setup", "passed", 2, None),
    ]
    texts = [e.payload.get("text") for e in log.events_since(0, run.id)]
    assert "setup: existing code: No linter and no runner" in texts
    prompt = runner.calls[2][0]
    assert "no code yet" not in prompt and "isn't in the repository yet" not in prompt
    with pytest.raises(RunLoopError, match="Plan new work first"):
        DraftJobs(
            registry,
            projects_dir=projects_dir,
            home=home,
            loop=RunLoop(
                registry, projects_dir=projects_dir, worktrees_dir=tmp_path / "w", home=home
            ),
            plans=plans,
            runner=runner,
        ).start("demo", "add a page")
    plans.approve("demo")
    plans.close()


def test_a_project_with_commands_has_no_stack_step(
    plan_project: Path, projects_dir: Path, home: Path, registry: RunRegistry
) -> None:
    plans = jobs(registry, projects_dir, home, FakeRunner(DASHBOARD_PLAN))
    run = plans.start("demo")
    plans.wait("demo", 30)
    assert "stack" not in {step[0] for step in steps(registry, run.id)}
    record = json.loads((plan_project / ".spoolhq" / "plan.json").read_text(encoding="utf-8"))
    assert set(record) == {"generated_at", "tickets", "understood"}

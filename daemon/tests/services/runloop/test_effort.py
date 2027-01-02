"""Which effort an agent of a run gets, and where the run keeps it (T176)."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from spoolhq.api.schemas.events import AgentStartedData
from spoolhq.services.agents import AgentEvent, AgentRunner, FakeRunner, Started, backends
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import PlanJobs
from spoolhq.services.runs import EventKind, RunLog, RunRegistry, RunStatus
from tests.conftest import DASHBOARD_PLAN, design_answer, plan_transcript, with_screens
from tests.services.runloop.conftest import LoopFactory, Transcripts
from tests.services.runloop.test_steps import run_once

ROLES = {
    "planner": {"effort": "high"},
    "implementer": {"effort": "low"},
    "reviewer": {"effort": "medium"},
}


class Asked(FakeRunner):
    """A fake that reports ``effort`` when it starts, as the adapters do."""

    def __init__(self, *args: Any, effort: str | None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.effort = effort

    def run(self, *args: Any, on_event: Callable[[AgentEvent], None], **kwargs: Any) -> Any:
        def noted(event: AgentEvent) -> None:
            on_event(replace(event, effort=self.effort) if isinstance(event, Started) else event)

        return super().run(*args, on_event=noted, **kwargs)


def started(log: RunLog, run_id: int) -> list[dict[str, Any]]:
    events = log.events_since(0, run_id=run_id)
    return [e.payload for e in events if e.kind is EventKind.AGENT_STARTED]


def use_efforts(monkeypatch: pytest.MonkeyPatch, projects_dir: Path, planner: AgentRunner) -> None:
    """Three efforts on one backend; only a runner made with the planner's can answer."""

    def make(base_url: str | None, model: str | None, effort: str | None) -> AgentRunner:
        return planner if effort == "high" else FakeRunner([])

    monkeypatch.setitem(backends.BACKENDS, "claude-code-cli", make)
    settings = load_project("demo", projects_dir=projects_dir)
    agents = type(settings.agents).model_validate(ROLES)
    save_project(settings.model_copy(update={"agents": agents}), projects_dir=projects_dir)


def test_the_design_run_and_the_plan_get_the_planners_effort(
    monkeypatch: pytest.MonkeyPatch,
    ui_project: Path,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
) -> None:
    design = plan_transcript(tmp_path / "design.jsonl", design_answer())
    planner = Asked([design, DASHBOARD_PLAN], render=with_screens, effort="high")
    use_efforts(monkeypatch, projects_dir, planner)
    registry = RunRegistry("test-instance")
    try:
        jobs = PlanJobs(registry, projects_dir=projects_dir, home=home)
        run = jobs.start("demo")
        jobs.wait("demo", 30)
        log = registry.get("demo").run_log
        assert log.get_run(run.id).status is RunStatus.DONE, log.get_run(run.id).reason
        assert len(planner.calls) == 2
        found = started(log, run.id)
        assert [(entry["role"], entry["effort"]) for entry in found] == [("planner", "high")] * 2
    finally:
        registry.close()


def test_a_run_records_what_its_implementer_and_reviewer_were_asked_for(
    make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    loop, _ = make_loop(
        Asked([transcripts.implement()], effort="low"),
        Asked([transcripts.review("approve")], effort=None),
    )
    run_id = run_once(loop)
    log = registry.get("demo").run_log
    found = started(log, run_id)
    assert [(entry["role"], entry["effort"]) for entry in found] == [
        ("implementer", "low"),
        ("reviewer", None),
    ]
    assert all(entry["model"] for entry in found)
    # The reviewer's own messages stay out of the implementer's transcript.
    events = log.events_since(0, run_id=run_id)
    reviewed = next(e.id for e in events if e.payload.get("role") == "reviewer")
    assert not [e for e in events if e.id > reviewed and e.kind.value.startswith("agent.")]


def test_a_start_stored_without_an_effort_is_still_read() -> None:
    assert AgentStartedData.model_validate({"role": "implementer", "model": "m"}).effort is None

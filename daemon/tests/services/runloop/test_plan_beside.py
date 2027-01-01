"""Planning beside the tickets: what the user and a ticket run do while the planner works is
kept, the plan run's steps and activity, and cancelling it (T121)."""

import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import AgentPolicy, AgentRunner, FakeRunner, RunResult
from spoolhq.services.planner import add_feature, store
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import PlanJobs, RunLoopError
from spoolhq.services.runs import EventKind, Run, RunRegistry, RunStatus
from spoolhq.services.scheduler import (
    NewTicket,
    SchedulerError,
    apply_transition,
    create_ticket,
    edit_ticket,
    next_ready,
    ticket_files_lock,
)
from spoolhq.services.tickets import Report, Ticket, list_tickets, load_ticket
from tests.conftest import answered, design_answer, plan_transcript, with_screens
from tests.services.runloop.conftest import Hooked, LoopFactory, Transcripts, write_ticket

NEW = NewTicket(title="Mine", done_when="- [ ] it works")
SPEC = "# Objective\nMore hellos.\n"
NO_UI = "# UI spec\n\n## No UI\nA command-line tool.\n"

Act = Callable[[AgentPolicy], object]


def planned(ticket_id: str, *deps: str, scope: str = "Do it") -> dict[str, Any]:
    item = {"text": "`f(1)` returns 2", "check": "diff"}
    return {
        "id": ticket_id,
        "title": f"Planned {ticket_id}",
        "phase": 1,
        "purpose": "Needed.",
        "depends_on": list(deps),
        "estimate_h": 2,
        "review_required": False,
        "scope": [scope],
        "done_when": [item],
        "interface": [],
    }


@pytest.fixture
def plans(
    registry: RunRegistry, project: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> Iterator[Callable[..., PlanJobs]]:
    """``plans(plan, …)``: jobs whose agent gives these answers in turn; ``acts`` are called
    as each of its runs starts. The design run is off unless ``ui``."""
    (project / "CONTEXT.md").write_text(SPEC, encoding="utf-8")
    made: list[PlanJobs] = []

    def make(
        *answers: dict[str, Any] | str,
        acts: tuple[Act, ...] = (),
        ui: bool = False,
        runner: AgentRunner | None = None,
    ) -> PlanJobs:
        settings = load_project("demo", projects_dir=projects_dir)
        settings.context.ui_spec = ui
        save_project(settings, projects_dir=projects_dir)
        files = [
            plan_transcript(
                tmp_path / f"p{len(made)}-{n}.jsonl", answer, reads=["README.md"], spec=SPEC
            )
            for n, answer in enumerate(answers)
        ]
        todo = list(acts)
        inner = runner or FakeRunner(files, render=with_screens)
        hooked = Hooked(inner, lambda policy: todo.pop(0)(policy) if todo else None)
        jobs = PlanJobs(registry, projects_dir=projects_dir, home=home, runner=hooked)
        made.append(jobs)
        return jobs

    yield make
    for jobs in made:
        jobs.close()


def go(jobs: PlanJobs, registry: RunRegistry, feature: str | None = None) -> Run:
    run = jobs.start("demo", feature=feature)
    jobs.wait("demo", 30)
    assert not jobs.planning("demo")
    return registry.get("demo").run_log.get_run(run.id)


def tickets(projects_dir: Path) -> dict[str, Ticket]:
    listing = list_tickets("demo", projects_dir=projects_dir)
    assert listing.invalid == []
    found = {ticket.id: ticket for ticket in listing.tickets}
    assert len(found) == len(listing.tickets)  # no number twice
    return found


def files(project: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (project / "tickets").iterdir()}


def events(registry: RunRegistry, run_id: int, kind: EventKind) -> list[dict[str, Any]]:
    found = registry.get("demo").run_log.events_since(0, run_id, limit=10_000)
    return [dict(event.payload) for event in found if event.kind is kind]


def steps(registry: RunRegistry, run: Run) -> list[tuple[str, str, int]]:
    found = events(registry, run.id, EventKind.STEP)
    return [(e["step"], e["state"], e["attempt"]) for e in found]


def phases(registry: RunRegistry, run: Run) -> list[str]:
    return [e["text"] for e in events(registry, run.id, EventKind.RUN_PHASE)]


CODE_MAP = [("code_map", "running", 1), ("code_map", "skipped", 1)]


# --- the tickets are written against what is there now -------------------------------------


def test_what_the_user_does_while_the_planner_works_is_kept(
    plans: Callable[..., PlanJobs],
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
) -> None:
    ids = ("T04", "T05", "T06", "T07")
    first = {"tickets": [planned(ticket_id) for ticket_id in ids]}
    assert go(plans(first), registry).status is RunStatus.DONE
    kept: dict[str, bytes] = {}

    def user(_policy: AgentPolicy) -> None:
        edited = load_ticket("demo", "T04", projects_dir=projects_dir)
        body = edited.body.replace("Do it", "Do it my way")
        edit_ticket("demo", "T04", edited.meta, body, projects_dir=projects_dir)
        apply_transition("demo", "T05", "ready", projects_dir=projects_dir)
        next((project / "tickets").glob("T06-*")).unlink()
        assert create_ticket("demo", NEW, projects_dir=projects_dir).id == "T08"
        apply_transition("demo", "T01", "running", projects_dir=projects_dir)
        apply_transition("demo", "T01", "done", projects_dir=projects_dir)
        kept.update({n: b for n, b in files(project).items() if not n.startswith("T07")})

    again = {
        "tickets": [
            planned("T04", scope="After T01 and before T05"),
            planned("T05", "T04", "T01"),
            planned("T06", "T05"),
            planned("T08", "T06"),
        ]
    }
    run = go(plans(again, acts=(user,)), registry)

    assert run.status is RunStatus.DONE
    now = files(project)
    assert {name: now[name] for name in kept} == kept
    found = tickets(projects_dir)
    assert sorted(found) == [
        *("T01", "T02", "T03", "T04", "T05", "T06"),  # T06: the planner's, the user's is gone
        *("T08", "T09", "T10", "T11"),
    ]
    assert found["T10"].meta.depends_on == ["T09", "T01"]
    assert found["T06"].meta.depends_on == ["T10"]
    assert found["T11"].meta.depends_on == ["T06"]
    assert "After T01 and before T10" in found["T09"].body
    assert phases(registry, run) == [
        "no code map on this system yet",
        "T04 is now T09: the number was taken while planning",
        "T05 is now T10: the number was taken while planning",
        "T08 is now T11: the number was taken while planning",
    ]


def test_an_invalid_file_the_user_leaves_keeps_its_number(
    plans: Callable[..., PlanJobs], registry: RunRegistry, project: Path, projects_dir: Path
) -> None:
    broken = project / "tickets" / "T04-mine.md"

    def leave(_policy: AgentPolicy) -> None:
        broken.write_text("not yet", encoding="utf-8")

    run = go(plans({"tickets": [planned("T04")]}, acts=(leave,)), registry)
    assert run.status is RunStatus.DONE
    assert broken.read_text(encoding="utf-8") == "not yet"
    assert load_ticket("demo", "T05", projects_dir=projects_dir).meta.title == "Planned T05"


def test_new_tickets_may_depend_on_tickets_in_any_status(
    plans: Callable[..., PlanJobs], registry: RunRegistry, project: Path, projects_dir: Path
) -> None:
    write_ticket(project, "T01", status="done")
    write_ticket(project, "T02", status="running")
    jobs = plans({"tickets": [planned("T04", "T01", "T02", "T03")]})
    assert go(jobs, registry).status is RunStatus.DONE
    assert jobs.overview("demo").problems == ()
    assert jobs.approve("demo") == ("T04",)


def test_a_dependency_deleted_while_planning_is_a_plan_problem_and_stops_no_run(
    plans: Callable[..., PlanJobs], registry: RunRegistry, project: Path, projects_dir: Path
) -> None:

    def gone(_policy: AgentPolicy) -> None:
        (project / "tickets" / "T03-say-hello.md").unlink()

    jobs = plans({"tickets": [planned("T04", "T03")]}, acts=(gone,))
    assert go(jobs, registry).status is RunStatus.DONE
    assert [p.code for p in jobs.overview("demo").problems] == ["unknown_dependency"]
    ready = next_ready(list(tickets(projects_dir).values()))
    assert ready is not None and ready.id == "T01"
    apply_transition("demo", "T01", "running", projects_dir=projects_dir)


@pytest.mark.parametrize("other", ["pick", "add", "approve"])
def test_a_plan_being_written_is_never_seen_half_done(
    plans: Callable[..., PlanJobs],
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    other: str,
) -> None:
    """The other side starts while the old drafts are moved aside, and has to wait."""
    old = {"tickets": [planned("T04"), planned("T05", "T04")]}
    assert go(plans(old), registry).status is RunStatus.DONE
    loop, _ = make_loop([transcripts.implement()], [transcripts.review("approve")])
    jobs = plans({"tickets": [planned("T04"), planned("T05", "T04"), planned("T06", "T05")]})
    seen: list[object] = []

    def act() -> None:
        if other == "pick":
            picked = loop._pick("demo", None)
            seen.append((picked.id if picked else None, len(loop._listing("demo").tickets)))
        elif other == "add":
            seen.append(create_ticket("demo", NEW, projects_dir=projects_dir).id)
        else:
            seen.append(jobs.approve("demo"))

    thread = threading.Thread(target=act)
    real = store.replace_all

    def slow(writes: dict[Path, str], deletes: list[Path]) -> None:
        if not thread.ident:
            thread.start()
            time.sleep(0.3)
            assert seen == []
        real(writes, deletes)

    monkeypatch.setattr(store, "replace_all", slow)
    assert go(jobs, registry).status is RunStatus.DONE
    thread.join(20)
    assert not thread.is_alive()
    expected = {"pick": ("T01", 6), "add": "T07", "approve": ("T04", "T05", "T06")}
    assert seen == [expected[other]]
    tickets(projects_dir)


def test_the_lock_is_free_while_the_agent_works(
    plans: Callable[..., PlanJobs], registry: RunRegistry, project: Path
) -> None:
    def take(_policy: AgentPolicy) -> None:
        with ticket_files_lock(project):
            pass

    assert go(plans({"tickets": [planned("T04")]}, acts=(take,)), registry).status is RunStatus.DONE


# --- beside a ticket run --------------------------------------------------------------------


def test_a_ticket_run_starts_merges_and_goes_on_while_a_plan_is_made(
    plans: Callable[..., PlanJobs],
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
) -> None:
    loop, _ = make_loop(
        [transcripts.implement({"hello.py": f"x = {n}\n"}) for n in range(3)],
        [transcripts.review("approve") for _ in range(3)],
    )

    def run_all(_policy: AgentPolicy) -> None:
        run = loop.start("demo", "all")
        current = loop.current("demo").run
        assert current is not None and current.ticket_id != "plan"
        latest = jobs.latest("demo")
        assert latest is not None and latest.run.status is RunStatus.RUNNING
        assert latest.run.id != run.id and latest.attempt == 1
        loop.wait("demo", 60)

    jobs = plans({"tickets": [planned("T04", "T03")]}, acts=(run_all,))
    plan = go(jobs, registry)

    assert plan.status is RunStatus.DONE
    statuses = {i: t.meta.status for i, t in tickets(projects_dir).items()}
    assert statuses == {"T01": "done", "T02": "done", "T03": "done", "T04": "draft"}
    log = registry.get("demo").run_log
    runs = [run for run in log.list_runs() if run.id != plan.id]
    assert [run.status for run in runs] == [RunStatus.DONE] * 3
    assert {name for name, *_ in steps(registry, plan)} == {"code_map", "ui_spec", "plan"}
    for run in runs:
        assert {name for name, *_ in steps(registry, run)}.isdisjoint(
            {"code_map", "ui_spec", "plan"}
        )


# --- steps and activity ---------------------------------------------------------------------


def test_the_steps_of_a_plan_and_its_tool_calls(
    plans: Callable[..., PlanJobs], registry: RunRegistry
) -> None:
    answers = (design_answer(), {"tickets": [planned("T04")]})
    run = go(plans(*answers, ui=True), registry)
    assert steps(registry, run) == [
        *CODE_MAP,
        ("ui_spec", "running", 1),
        ("ui_spec", "passed", 1),
        ("plan", "running", 1),
        ("plan", "passed", 1),
    ]
    log = registry.get("demo").run_log
    [attempt] = log.list_attempts(run.id)
    calls = [e for e in log.events_since(0, run.id) if e.kind is EventKind.AGENT_TOOL_CALL]
    assert [c.payload["name"] for c in calls] == ["Read", "Read"]
    assert {c.attempt_id for c in calls} == {attempt.id}

    again = go(plans({"tickets": [planned("T04")]}, ui=True), registry)
    reused = events(registry, again.id, EventKind.STEP)[3]
    assert (reused["step"], reused["state"]) == ("ui_spec", "skipped")
    assert reused["reused"] == "unchanged, reused"


def test_the_steps_without_a_design_run_with_no_ui_and_with_a_second_try(
    plans: Callable[..., PlanJobs], registry: RunRegistry
) -> None:
    off = go(plans("no plan", {"tickets": [planned("T04")]}), registry)
    assert steps(registry, off) == [
        *CODE_MAP,
        ("ui_spec", "skipped", 1),
        ("plan", "running", 1),
        ("plan", "running", 2),
        ("plan", "passed", 2),
    ]
    answers = ("no spec", design_answer(NO_UI), {"tickets": [planned("T04")]})
    no_ui = go(plans(*answers, ui=True), registry)
    assert steps(registry, no_ui)[2:5] == [
        ("ui_spec", "running", 1),
        ("ui_spec", "running", 2),
        ("ui_spec", "passed", 2),
    ]


def test_a_failed_step_and_an_agent_that_raises(
    plans: Callable[..., PlanJobs], registry: RunRegistry
) -> None:
    failed = go(plans("no spec", "no spec", ui=True), registry)
    assert failed.status is RunStatus.BLOCKED
    assert steps(registry, failed)[-1] == ("ui_spec", "failed", 2)

    def boom(_policy: AgentPolicy) -> None:
        raise RuntimeError("the agent is gone")

    raised = go(plans("x", acts=(boom,)), registry)
    assert raised.reason == "internal error: the agent is gone"
    assert steps(registry, raised)[-1] == ("plan", "failed", 1)


# --- cancel ---------------------------------------------------------------------------------


@pytest.mark.parametrize("when", ["design", "between", "planner", "before writing"])
def test_a_cancel_changes_no_ticket_and_leaves_nothing_running(
    plans: Callable[..., PlanJobs],
    registry: RunRegistry,
    project: Path,
    when: str,
) -> None:
    assert go(plans({"tickets": [planned("T04")]}), registry).status is RunStatus.DONE
    before = files(project)
    from spoolhq.services.runloop import planning

    patch = pytest.MonkeyPatch()  # its own: undoing the shared one would undo the test home
    jobs: PlanJobs

    def cancel(_policy: AgentPolicy) -> None:
        jobs.cancel("demo")
        jobs.cancel("demo")  # two in a row are fine

    def nothing(_policy: AgentPolicy) -> None:
        pass

    acts = {"design": (cancel,), "planner": (nothing, cancel)}.get(when, ())
    jobs = plans(design_answer(), {"tickets": [planned("T04"), planned("T05")]}, ui=True, acts=acts)
    if when == "between":
        real = planning.add_usage
        patch.setattr(planning, "add_usage", lambda *a: (real(*a), jobs.cancel("demo")))
    if when == "before writing":
        ids = store.used_ids
        patch.setattr(store, "used_ids", lambda *a, **k: (jobs.cancel("demo"), ids(*a, **k))[1])
    run = go(jobs, registry)

    assert (run.status, run.reason) == (RunStatus.CANCELLED, "cancelled by the user")
    assert files(project) == before
    last = {name: state for name, state, _ in steps(registry, run)}
    assert "running" not in last.values()
    assert not [t for t in threading.enumerate() if t.name == "plan-demo"]
    assert (project / "UI.md").exists() is (when != "design")
    with pytest.raises(RunLoopError, match="^no plan is being generated for 'demo'$"):
        jobs.cancel("demo")
    patch.undo()
    if when != "design":  # the next plan needs no design run
        again = go(plans({"tickets": [planned("T04")]}, ui=True), registry)
        assert again.status is RunStatus.DONE
        assert ("ui_spec", "skipped", 1) in steps(registry, again)


def test_a_cancel_leaves_a_ticket_run_alone(
    plans: Callable[..., PlanJobs],
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
) -> None:
    release = threading.Event()
    implementer = Hooked(FakeRunner([transcripts.implement()]), lambda _policy: release.wait(20))
    loop, _ = make_loop(implementer, [transcripts.review("approve")])
    ticket_run = loop.start("demo")
    jobs = plans("x", acts=(lambda _policy: jobs.cancel("demo"),))
    assert go(jobs, registry).status is RunStatus.CANCELLED
    assert loop.current("demo").active
    release.set()
    loop.wait("demo", 30)
    assert registry.get("demo").run_log.get_run(ticket_run.id).status is RunStatus.DONE


def test_the_run_that_writes_acceptance_cases_is_no_plan_run(
    plans: Callable[..., PlanJobs], registry: RunRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spoolhq.services.runloop import planning

    release = threading.Event()
    real = planning.author_plan

    def slow(*args: Any, **kwargs: Any) -> Any:
        release.wait(20)
        return real(*args, **kwargs)

    monkeypatch.setattr(planning, "author_plan", slow)
    jobs = plans({"tickets": [planned("T04")]}, "no cases", "no cases")
    plan = go(jobs, registry)
    assert jobs.approve("demo") == ("T04",)
    try:
        assert len(registry.get("demo").run_log.list_runs()) == 2
        with pytest.raises(RunLoopError, match="no plan is being generated"):
            jobs.cancel("demo")
        latest = jobs.latest("demo")
        assert latest is not None and latest.run.id == plan.id
    finally:
        release.set()
        jobs.wait("demo", 30)


def test_a_busy_lock_fails_the_plan_and_changes_nothing(
    plans: Callable[..., PlanJobs],
    registry: RunRegistry,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = files(project)

    def busy(*_args: object) -> None:
        raise SchedulerError("busy")

    real = store.write_plan

    def write(*args: Any, **kwargs: Any) -> Any:
        monkeypatch.setattr(store, "ticket_files_lock", busy)
        return real(*args, **kwargs)

    monkeypatch.setattr("spoolhq.services.planner.planner.write_plan", write)
    run = go(plans({"tickets": [planned("T04")]}), registry)
    assert run.reason == "cannot write the plan; nothing changed: busy"
    assert files(project) == before


def test_ids_are_whole_words() -> None:
    text = json.dumps("after T14, T140, T14x, xT14 and (T15)")
    changed = store.rename_ids(text, {"T14": "T16", "T15": "T14"})
    assert json.loads(changed) == "after T16, T140, T14x, xT14 and (T14)"


def test_what_code_changed_in_the_plan_is_in_the_runs_events(
    plans: Callable[..., PlanJobs], registry: RunRegistry, tmp_path: Path
) -> None:
    answer = {
        "tickets": [
            {**planned("T08"), "ui_shell": True},
            {**planned("T09"), "screens": ["home"]},
        ]
    }
    runner = FakeRunner(
        [
            plan_transcript(tmp_path / "design.jsonl", design_answer()),
            plan_transcript(tmp_path / "plan.jsonl", answer, spec=SPEC),
        ]
    )
    run = go(plans(ui=True, runner=runner), registry)
    assert run.status is RunStatus.DONE, run.reason
    assert phases(registry, run)[-1] == "T09 now depends on T08, which builds the app shell"


# --- one feature --------------------------------------------------------------------------


BRIEF = "Say goodbye.\n\n- It names the reader."


def add_brief(projects_dir: Path) -> str:
    """F01's brief; the task its plan is made from."""
    return add_feature("demo", "Goodbyes", BRIEF, projects_dir=projects_dir).task


@pytest.mark.parametrize("work", ["F01", "B01"])
def test_a_feature_or_bug_is_planned_while_a_ticket_runs(
    plans: Callable[..., PlanJobs],
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
    work: str,
) -> None:
    if work == "F01":
        task = add_brief(projects_dir)
    else:
        text = Report("No goodbye.", "It says goodbye.", "").text
        task = add_feature("demo", "Silence", text, kind="bug", projects_dir=projects_dir).task
    release = threading.Event()
    implementer = Hooked(FakeRunner([transcripts.implement()]), lambda _policy: release.wait(20))
    loop, _ = make_loop(implementer, [transcripts.review("approve")])
    ticket_run = loop.start("demo")
    try:
        answer = answered({"tickets": [planned("T04", "T01", "T03")]}, task)
        if work == "B01":
            answer["coverage"][1] = {"part": "S2", "items": ["T04.1"]}
        plan = go(plans(answer), registry, work)
        assert (plan.status, plan.reason) == (RunStatus.DONE, f"1 draft tickets written for {work}")
        assert loop.current("demo").active
        assert tickets(projects_dir)["T04"].meta.feature == work
    finally:
        release.set()
        loop.wait("demo", 30)
    assert registry.get("demo").run_log.get_run(ticket_run.id).status is RunStatus.DONE


def test_the_design_run_of_a_feature_gets_the_brief_and_the_product(
    plans: Callable[..., PlanJobs], registry: RunRegistry, project: Path, projects_dir: Path
) -> None:
    task = add_brief(projects_dir)
    answer = answered({"tickets": [planned("T04")]}, task)
    seen: list[str] = []

    class Seeing(FakeRunner):
        def run(self, prompt: str, *args: Any, **kwargs: Any) -> RunResult:
            seen.append(prompt)
            return super().run(prompt, *args, **kwargs)

    made = project / "answers"
    made.mkdir()
    files = [
        plan_transcript(made / "d.jsonl", design_answer(), reads=["README.md"]),
        plan_transcript(made / "p.jsonl", answer, reads=["README.md"]),
    ]
    runner = Seeing(files, render=with_screens)
    assert go(plans(ui=True, runner=runner), registry, "F01").status is RunStatus.DONE
    design, planner = seen
    for prompt in seen:
        assert task in prompt and "More hellos." in prompt.split("<product>\n")[1]
    assert "More hellos." not in design.split("<product>\n")[0]
    assert "\n<ui_spec>\n" in planner


def test_a_feature_is_refused_beside_other_work_on_the_plan(
    plans: Callable[..., PlanJobs], registry: RunRegistry, project: Path, projects_dir: Path
) -> None:
    jobs = plans()
    with pytest.raises(RunLoopError, match="^no feature F01 in project 'demo'$"):
        jobs.start("demo", feature="F01")
    add_brief(projects_dir)
    jobs.others.append(lambda project: f"'{project}' is being described")
    with pytest.raises(RunLoopError, match="^'demo' is being described$"):
        jobs.start("demo", feature="F01")
    assert registry.get("demo").run_log.list_runs() == []

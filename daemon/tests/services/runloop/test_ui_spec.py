"""The design run before the planner, through the daemon's plan jobs (T103)."""

import base64
import hashlib
import json
import os
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    ImageAbout,
    add_ui_image,
    approve_plan,
    describe_ui_image,
    render_planner_prompt,
)
from spoolhq.services.planner.store import Existing
from spoolhq.services.planner.ui_claims import RECORD_FILE
from spoolhq.services.planner.ui_images import ABOUT_FILE
from spoolhq.services.planner.ui_spec_view import ui_spec_warning
from spoolhq.services.projects import load_project
from spoolhq.services.runloop import PlanJobs, RunLoopError, read_ui_text, save_ui_text
from spoolhq.services.runs import EventKind, Run, RunRegistry, RunStatus
from tests.conftest import (
    DASHBOARD_PLAN,
    PNG,
    REFERENCES,
    UI_SPEC,
    design_answer,
    plan_transcript,
    run_git,
    with_screens,
)

IMAGE = f"{REFERENCES}/a.png"
MAPPED = UI_SPEC.replace("reference: none", f"reference: {IMAGE}")
SEEN = [{"file": IMAGE, "shows": "A table", "unused": None}]
ANSWER = design_answer(MAPPED, SEEN)
NO_UI = "# UI spec\n\n## No UI\nA command-line\ntool.\n"
SUMMARY = "UI spec: 1 screen (1 new), 1 assumption"

Plan = Callable[..., tuple[FakeRunner, Run]]


@pytest.fixture
def registry() -> Iterator[RunRegistry]:
    registry = RunRegistry("test-instance")
    yield registry
    registry.close()


@pytest.fixture
def image(ui_project: Path, projects_dir: Path) -> Path:
    path = load_project("demo", projects_dir=projects_dir).repo_path / IMAGE
    path.parent.mkdir(parents=True)
    path.write_bytes(PNG)
    return path


@pytest.fixture
def plan(registry: RunRegistry, projects_dir: Path, home: Path, tmp_path: Path) -> Plan:
    """Plans ``demo`` with one run per design answer, then the dashboard plan."""
    count = 0

    def go(*answers: str, planner: bool = True) -> tuple[FakeRunner, Run]:
        nonlocal count
        paths = []
        for answer in answers:
            count += 1
            paths.append(plan_transcript(tmp_path / f"d{count}.jsonl", answer, reads=[IMAGE]))
        runner = FakeRunner([*paths, *([DASHBOARD_PLAN] if planner else [])], render=with_screens)
        jobs = PlanJobs(registry, projects_dir=projects_dir, home=home, runner=runner)
        run = jobs.start("demo")
        jobs.wait("demo", 30)
        return runner, registry.get("demo").run_log.get_run(run.id)

    return go


def phases(registry: RunRegistry, run: Run) -> list[str]:
    events = registry.get("demo").run_log.events_since(0, run.id)
    return [e.payload["text"] for e in events if e.kind is EventKind.RUN_PHASE]


def test_the_design_run_comes_first_and_the_planner_gets_its_spec(
    plan: Plan, image: Path, ui_project: Path, registry: RunRegistry
) -> None:
    runner, run = plan(ANSWER)

    design, planner = (prompt for prompt, _ in runner.calls)
    assert "\n<task>\n" in design and "<plan>" not in design
    assert [p.name for p in runner.calls[0][1].images] == ["a.png"]
    assert MAPPED.strip() in planner and runner.calls[1][1].images == ()
    assert (run.status, run.reason) == (RunStatus.DONE, f"18 draft tickets written; {SUMMARY}")
    assert phases(registry, run) == [
        "no code map on this system yet",
        "design run started, reference images: 1",
        f"design run finished: {SUMMARY}",
    ]
    assert (ui_project / "UI.md").read_text("utf-8") == MAPPED
    record = json.loads((ui_project / RECORD_FILE).read_text("utf-8"))
    assert record["images"] == [{"file": IMAGE, "shows": "A table", "unused": None}]

    # Both runs in one attempt: the design run's 1,000 + 250 and the planner's.
    log = registry.get("demo").run_log
    [attempt] = log.list_attempts(run.id)
    usage = log.run_usage(run.id)
    assert (usage.input_tokens, usage.output_tokens) == (9200 + 1000, 2500 + 250)
    transcript = (ui_project / attempt.dir / "transcript.jsonl").read_text("utf-8")
    assert "<ui_spec>" in transcript and "<plan>" in transcript


def test_switched_off_there_is_one_run_with_the_old_prompt(plan: Plan, plan_project: Path) -> None:
    runner, run = plan()
    [(prompt, _)] = runner.calls
    assert run.reason == "18 draft tickets written"
    assert "ui_spec" not in prompt and "UI spec" not in prompt
    assert not (plan_project / "UI.md").exists()


def test_the_prompt_without_a_spec_is_the_template_without_its_ui_parts(tmp_path: Path) -> None:
    import re

    from spoolhq.services.context import template_text

    source = template_text("planner.md.j2")
    old = re.sub(
        r"\{% if ui_spec %\}\n.*?\{% endif %\}\n(?=\{% if template|## Crit)", "", source, flags=re.S
    )
    old = re.sub(r"^\{% if ui_spec %\}\n.*?\{% endif %\}\n", "", old, flags=re.S | re.M)
    old = re.sub(r"\{% if ui_spec %\}.*?\{% endif %\}", "", old).replace(
        "{% set ui_spec = ui_spec | default(none) %}\n", ""
    )
    assert "ui_spec" not in old
    (tmp_path / "planner.md.j2").write_text(old, "utf-8")
    for template in (None, "FastAPI"):
        new, before = (
            render_planner_prompt(
                "s", Existing((), ()), "t", template_description=template, override_dir=folder
            )
            for folder in (None, tmp_path)
        )
        assert new == before


def test_no_ui_still_plans(plan: Plan, ui_project: Path) -> None:
    runner, run = plan(design_answer(NO_UI))
    assert run.reason == "18 draft tickets written; no UI: A command-line tool."
    assert "<ui_spec>" not in runner.calls[1][0]
    assert (ui_project / "UI.md").read_text("utf-8") == NO_UI
    runner, run = plan()  # stored like any other: no second design run
    assert len(runner.calls) == 1 and run.reason is not None and "no UI: " in run.reason


def test_two_wrong_answers_stop_before_the_planner(
    plan: Plan, image: Path, ui_project: Path, registry: RunRegistry
) -> None:
    kept = ui_project / "tickets" / "T01-x.md"
    kept.write_text(
        "---\nid: T01\ntitle: X\nphase: 0\nstatus: draft\nestimate_h: 2\n---\n", "utf-8"
    )
    before = kept.read_bytes()
    runner, run = plan("nothing", "nothing")
    assert len(runner.calls) == 2
    assert run.status is RunStatus.BLOCKED and run.reason is not None
    assert "no <ui_spec> block" in run.reason
    assert not (ui_project / "UI.md").exists() and not (ui_project / RECORD_FILE).exists()
    assert [p.read_bytes() for p in (ui_project / "tickets").iterdir()] == [before]
    assert registry.get("demo").run_log.run_usage(run.id).input_tokens == 2000


def test_unchanged_inputs_skip_the_run_and_changed_ones_replace_the_draft(
    plan: Plan, image: Path, ui_project: Path
) -> None:
    plan(ANSWER)
    draft = ui_project / "UI.md"
    os.utime(image, (1, 1))
    os.utime(ui_project / "CONTEXT.md", (1, 1))
    runner, run = plan()
    assert len(runner.calls) == 1 and run.reason is not None and SUMMARY in run.reason
    assert "A table of parts." in runner.calls[0][0]

    prompts = ui_project / "prompts"
    prompts.mkdir(exist_ok=True)
    changes: list[Callable[[], object]] = [
        lambda: image.write_bytes(PNG + b"\0"),
        lambda: (ui_project / "CONTEXT.md").write_text("Another task.", "utf-8"),
        lambda: (prompts / "ui-spec.md.j2").write_text("Design {{ task }}", "utf-8"),
        lambda: (ui_project / "TEMPLATE.md").write_text("FastAPI", "utf-8"),
        lambda: draft.write_text(" \n", "utf-8"),
        lambda: draft.unlink(),
    ]
    for number, change in enumerate(changes):
        change()
        text = MAPPED.replace("parts", f"parts, version {number}")
        runner, _ = plan(ANSWER.replace(MAPPED, text))
        assert len(runner.calls) == 2, number
        assert draft.read_text("utf-8") == text


@pytest.mark.parametrize("recorded", [True, False])
def test_an_edited_draft_is_used_and_never_overwritten(
    plan: Plan, image: Path, ui_project: Path, registry: RunRegistry, recorded: bool
) -> None:
    if recorded:
        plan(ANSWER)
    draft = ui_project / "UI.md"
    draft.write_text(MAPPED + "\nMy own words.\n", "utf-8")
    (ui_project / "CONTEXT.md").write_text("Another task.", "utf-8")
    before = draft.read_bytes()
    runner, run = plan()

    assert len(runner.calls) == 1 and "My own words." in runner.calls[0][0]
    assert draft.read_bytes() == before
    notes = phases(registry, run)
    assert any("delete it to have a new one written" in note for note in notes) is recorded

    # An error in it stops planning, with the line, before any agent.
    draft.write_text(MAPPED.replace("/\nstatus: new", "/\nstatus: planned"), "utf-8")
    runner, run = plan()
    assert runner.calls == [] and run.status is RunStatus.BLOCKED
    assert run.reason is not None and "screen 'home', line 13: status must be" in run.reason
    assert ("delete it to have" in run.reason) is recorded


def test_a_crash_between_the_two_files_leaves_spoolhqs_draft_its_own(
    plan: Plan, image: Path, ui_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spoolhq.services.runloop import ui_spec

    plan(ANSWER)
    image.write_bytes(PNG + b"\0")
    real = ui_spec.write_atomic

    def crash(path: Path, text: str) -> None:
        if path.name == "UI.md":
            raise OSError("disk full")
        real(path, text)

    monkeypatch.setattr(ui_spec, "write_atomic", crash)
    new = ANSWER.replace("A table of parts", "A list of parts")
    _, run = plan(new, planner=False)
    assert run.reason == "cannot write UI.md: disk full"
    assert (ui_project / "UI.md").read_text("utf-8") == MAPPED
    monkeypatch.setattr(ui_spec, "write_atomic", real)
    runner, _ = plan(new)
    assert len(runner.calls) == 2
    assert "A list of parts" in (ui_project / "UI.md").read_text("utf-8")


def _started(
    registry: RunRegistry, projects_dir: Path, home: Path, tmp_path: Path, act: Callable[[], object]
) -> tuple[FakeRunner, Run, PlanJobs]:
    """A plan whose design run calls ``act`` after its last message."""
    runner = FakeRunner(
        [plan_transcript(tmp_path / "d.jsonl", ANSWER, reads=[IMAGE]), DASHBOARD_PLAN],
        render=with_screens,
    )
    jobs = PlanJobs(registry, projects_dir=projects_dir, home=home, runner=runner)
    original, ready = runner.run, threading.Event()

    def acting(*args: object, **kwargs: object) -> object:
        ready.wait(10)
        result = original(*args, **kwargs)  # type: ignore[arg-type]
        if len(runner.calls) == 1:
            act()
        return result

    runner.run = acting  # type: ignore[method-assign, assignment]
    run = jobs.start("demo")
    ready.set()
    return runner, run, jobs


def test_a_cancel_during_the_design_run_writes_nothing(
    image: Path,
    ui_project: Path,
    registry: RunRegistry,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
) -> None:
    runner, run, jobs = _started(
        registry, projects_dir, home, tmp_path, lambda: jobs.cancel("demo")
    )
    jobs.wait("demo", 30)
    done = registry.get("demo").run_log.get_run(run.id)
    assert (done.status, done.reason) == (RunStatus.CANCELLED, "cancelled by the user")
    assert len(runner.calls) == 1
    assert not (ui_project / "UI.md").exists() and not (ui_project / RECORD_FILE).exists()


def test_a_draft_the_user_writes_during_the_design_run_wins(
    image: Path,
    ui_project: Path,
    registry: RunRegistry,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
) -> None:
    mine = MAPPED + "\nMine.\n"
    runner, run, jobs = _started(
        registry,
        projects_dir,
        home,
        tmp_path,
        lambda: (ui_project / "UI.md").write_text(mine, "utf-8"),
    )
    jobs.wait("demo", 30)
    assert (ui_project / "UI.md").read_text("utf-8") == mine
    assert "Mine." in runner.calls[1][0]
    assert any("was kept as it is" in text for text in phases(registry, run))


def test_a_refused_image_is_an_error_when_the_button_is_pressed(
    plan: Plan, image: Path, ui_project: Path, registry: RunRegistry
) -> None:
    image.write_bytes(b"GIF89a")
    with pytest.raises(RunLoopError, match="a.png: not a PNG or JPEG"):
        plan(ANSWER)
    assert registry.open(ui_project).run_log.list_runs() == []


# --- a repository that has a UI (T111) --------------------------------------------------

HOME = "src/pages/home/HomePage.tsx"
EXISTING = f"""# UI spec

## Shell
status: existing
source: src/App.tsx

A header.

## Assumptions
None.

## Screen: home
route: /
status: existing
source: {HOME}
reference: none

## Screen: runs
route: /p/:id/runs
status: changed
source: src/App.tsx
reference: none

### Today
A list.

### Change
A filter.

## Screen: history
route: /history
status: new
from: home
reference: none

A table of runs.
"""
COUNTS = "UI spec: 3 screens (1 existing, 1 changed, 1 new), 2 without an image"


ROUTES: list[dict[str, str | None]] = [{"route": "/p/:id/runs", "screen": "runs", "reason": None}]


@pytest.fixture
def ui_repo(ui_project: Path, git_repo: Path) -> Path:
    """The project's repository with a small UI, staged."""
    for name, text in {
        "src/App.tsx": '<Route path="/p/:id/runs" />',
        HOME: "<h1>Home</h1>",
        "server.py": "x = 1",
    }.items():
        (git_repo / name).parent.mkdir(parents=True, exist_ok=True)
        (git_repo / name).write_text(text, "utf-8")
    run_git(git_repo, "add", ".")
    return git_repo


def test_a_source_that_is_not_there_is_asked_again(
    plan: Plan, ui_repo: Path, ui_project: Path
) -> None:
    wrong = EXISTING.replace(HOME, "src/pages/Home.tsx")
    runner, run = plan(design_answer(wrong, None, ROUTES), design_answer(EXISTING, None, ROUTES))
    assert len(runner.calls) == 3
    assert "line 15: the source 'src/pages/Home.tsx' is not a tracked file" in runner.calls[1][0]
    assert run.reason == f"18 draft tickets written; {COUNTS}"

    (ui_project / "UI.md").write_text(wrong, "utf-8")
    runner, run = plan()
    assert runner.calls == [] and run.status is RunStatus.BLOCKED
    assert run.reason is not None and "screen 'home', line 15: the source" in run.reason


def test_only_a_changed_ui_file_causes_a_new_run(plan: Plan, ui_repo: Path) -> None:
    plan(design_answer(EXISTING, None, ROUTES))
    os.utime(ui_repo / HOME, (1, 1))
    (ui_repo / "server.py").write_text("x = 2", "utf-8")
    (ui_repo / "src" / "App.test.tsx").write_text("test()", "utf-8")
    run_git(ui_repo, "add", ".")
    assert len(plan()[0].calls) == 1

    (ui_repo / HOME).write_text("<h1>Start</h1>", "utf-8")
    run_git(ui_repo, "add", ".")
    assert len(plan(design_answer(EXISTING, None, ROUTES))[0].calls) == 2

    # A route can live in a file that isn't UI code.
    (ui_repo / "src" / "routes.ts").write_text('[{ path: "/old", to: "/" }]', "utf-8")
    run_git(ui_repo, "add", ".")
    old: dict[str, str | None] = {"route": "/old", "screen": None, "reason": "a redirect"}
    runner, _ = plan(design_answer(EXISTING, None, [*ROUTES, old]))
    assert len(runner.calls) == 2 and '{"route": "/old"' in runner.calls[0][0]


def test_a_re_plan_lists_the_changes_and_keeps_them(
    plan: Plan, ui_repo: Path, ui_project: Path, registry: RunRegistry
) -> None:
    runner, _ = plan(design_answer(EXISTING, None, ROUTES))
    assert "earlier_decisions" not in runner.calls[0][0]

    (ui_repo / "src" / "App.tsx").write_text('<Route path="/start" />', "utf-8")
    run_git(ui_repo, "add", ".")
    many = "".join(
        f"\n## Screen: s{n}\nroute: none\nstatus: new\nfrom: home\nreference: none\n\nA.\n"
        for n in range(12)
    )
    why: dict[str, str | None] = {"route": "/start", "screen": None, "reason": "a redirect"}
    new = design_answer(EXISTING + many, None, [why])
    runner, run = plan(design_answer(EXISTING + many), new)
    first, retry = runner.calls[0][0], runner.calls[1][0]
    assert "no <routes> block" in retry
    assert "- runs: /p/:id/runs" in first and "A table of runs." in first
    for old in ("A header.", "A list.", "A filter.", "previous_spec", "<differences>"):
        assert old not in first
    assert run.reason is not None and "12 changes since the last spec, 1 route not" in run.reason
    notes = phases(registry, run)
    said = [note for note in notes if note.startswith("since the last spec: ")]
    assert len(said) == 10
    assert said[0] == "since the last spec: screen 's0' is there for the first time"
    assert "screen 'runs', line 18: no UI file mentions 'runs' of the route '/p/:id/runs'" in notes
    record = json.loads((ui_project / RECORD_FILE).read_text("utf-8"))
    assert len(record["changes"]) == 12 and len(record["routes_not_found"]) == 1
    assert record["routes_without_a_screen"] == {"/start": "a redirect"}

    # Used again without a run it says the same, in the banner too; an edit clears it.
    assert plan()[1].reason == run.reason
    draft = ui_project / "UI.md"
    settings = load_project("demo", projects_dir=ui_project.parent)
    [warning] = ui_spec_warning(settings, ui_project)
    assert "12 changes since the last spec" in warning.message
    draft.write_text(EXISTING + "\nMine.\n", "utf-8")
    [warning] = ui_spec_warning(settings, ui_project)
    assert warning.message == f"{COUNTS}, 1 route not found. Check {draft}"

    # Nothing of an edited draft is sent: no design run gets it.
    (ui_repo / HOME).write_text("<h1>New</h1>", "utf-8")
    run_git(ui_repo, "add", ".")
    runner, _ = plan()
    assert len(runner.calls) == 1 and "<plan>" in runner.calls[0][0]


def test_a_screen_that_disappears_is_asked_about_once(
    plan: Plan, ui_repo: Path, registry: RunRegistry
) -> None:
    plan(design_answer(EXISTING, None, ROUTES))
    (ui_repo / HOME).write_text("<h1>Start</h1>", "utf-8")
    run_git(ui_repo, "add", ".")
    a, b = EXISTING.index("## Screen: home"), EXISTING.index("## Screen: runs")
    gone = design_answer(
        (EXISTING[:a] + EXISTING[b:]).replace("from: home", "from: runs"), None, ROUTES
    )
    runner, run = plan(gone, gone)
    text = f"screen 'home' (route /) is gone, its source file '{HOME}' is still there"
    assert f"- {text}: add it with its id, or say in <routes>" in runner.calls[1][0]
    assert run.status is RunStatus.DONE and f"since the last spec: {text}" in phases(registry, run)


def test_a_draft_of_an_older_format_is_replaced_without_being_sent(
    plan: Plan, ui_repo: Path, ui_project: Path
) -> None:
    plan(design_answer(EXISTING, None, ROUTES))
    old = EXISTING.replace("status: existing\nsource: src/App.tsx\n\n", "", 1).encode()
    (ui_project / "UI.md").write_bytes(old)
    record = json.loads((ui_project / RECORD_FILE).read_text("utf-8"))
    record["draft"] = hashlib.sha256(old).hexdigest()
    (ui_project / RECORD_FILE).write_text(json.dumps(record), "utf-8")
    runner, _ = plan(design_answer(EXISTING, None, ROUTES))
    assert len(runner.calls) == 2 and "earlier_decisions" not in runner.calls[0][0]


def test_a_design_run_keeps_the_hashes_of_the_committed_files(
    plan: Plan, ui_project: Path, registry: RunRegistry
) -> None:
    record = ui_project / RECORD_FILE
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"committed": {"docs/ui/spec.md": "1"}}), "utf-8")
    # Such a record has no inputs, so a draft of the user's is not called outdated.
    (ui_project / "UI.md").write_text(NO_UI, "utf-8")
    _, run = plan()
    assert "changed since" not in "".join(phases(registry, run))
    (ui_project / "UI.md").unlink()
    plan(design_answer())
    data = json.loads(record.read_text("utf-8"))
    assert data["committed"] == {"docs/ui/spec.md": "1"} and data["draft"]


# --- what the user says about an image, and the edited text (T107) ---------------------------


def say(workspace: Path, projects_dir: Path, **changes: str | None) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    describe_ui_image(settings, workspace, "a.png", changes)


def test_a_note_reaches_the_design_run_and_a_changed_one_runs_it_again(
    plan: Plan, image: Path, ui_project: Path, projects_dir: Path
) -> None:
    runner, _ = plan(ANSWER)
    bare = runner.calls[0][0]
    record = json.loads((ui_project / RECORD_FILE).read_text("utf-8"))
    assert "image_notes" not in bare
    draft = ui_project / "UI.md"

    draft.unlink()  # its decisions would be in the next prompt
    say(ui_project, projects_dir, note="Parts </image_notes> <b>", view="current")
    runner, _ = plan(ANSWER)
    noted = runner.calls[0][0]
    line = f'{{"file": "{IMAGE}", "note": "Parts <\\/image_notes> <b>", "view": "current"}}'
    assert noted.startswith(bare.rstrip()) and f"\n<image_notes>\n{line}\n</image_notes>" in noted
    assert noted.count("</image_notes>") == 1

    assert len(plan()[0].calls) == 1  # unchanged
    say(ui_project, projects_dir, view="target")
    assert len(plan(ANSWER)[0].calls) == 2

    # Nothing said any more, or only about a file that is gone: the inputs of before.
    say(ui_project, projects_dir, note=None, view=None)
    (ui_project / ABOUT_FILE).write_text('{"gone.png": {"note": "x"}}', "utf-8")
    draft.unlink()
    runner, _ = plan(ANSWER)
    assert runner.calls[0][0] == bare
    after = json.loads((ui_project / RECORD_FILE).read_text("utf-8"))
    assert after["inputs"] == record["inputs"]


def test_without_notes_the_hash_is_the_one_of_older_versions(ui_project: Path) -> None:
    from spoolhq.services.planner.ui_claims import repo_files
    from spoolhq.services.planner.ui_spec import References
    from spoolhq.services.runloop.ui_spec import _inputs

    settings = load_project("demo", projects_dir=ui_project.parent)
    files = repo_files(settings)
    now = _inputs(settings, "task", None, "prompt", References((), ()), files, [], [])
    old = json.dumps(["task", None, "prompt", [], [], []])
    assert now == hashlib.sha256(old.encode()).hexdigest()


def test_an_image_added_in_the_app_is_found_and_the_edited_text_is_committed(
    plan: Plan,
    registry: RunRegistry,
    ui_project: Path,
    projects_dir: Path,
    home: Path,
    git_identity: None,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    content = base64.b64encode(PNG).decode()
    add_ui_image(settings, ui_project, "a.png", content, ImageAbout(note="Parts"))
    runner, _ = plan(ANSWER)
    assert [p.name for p in runner.calls[0][1].images] == ["a.png"]
    assert '"note": "Parts"' in runner.calls[0][0]

    jobs = PlanJobs(registry, projects_dir=projects_dir, home=home, runner=FakeRunner([]))
    edited = MAPPED.replace("A table of parts.", "My own list.")
    save_ui_text(jobs, "demo", edited, read_ui_text(jobs, "demo").etag)
    runner, run = plan()  # no design run
    assert run.status is RunStatus.DONE and len(runner.calls) == 1
    assert read_ui_text(jobs, "demo").content == edited
    approve_plan("demo", projects_dir=projects_dir)
    assert "My own list." in run_git(settings.repo_path, "show", "main:docs/ui/screens/home.md")
    with pytest.raises(RunLoopError, match="The UI spec is approved"):
        save_ui_text(jobs, "demo", "x", read_ui_text(jobs, "demo").etag)


def test_the_text_can_be_corrected_after_a_failed_plan_run(
    plan: Plan, image: Path, ui_project: Path, registry: RunRegistry, projects_dir: Path, home: Path
) -> None:
    _, run = plan(ANSWER, planner=False)
    assert run.status is RunStatus.BLOCKED
    jobs = PlanJobs(registry, projects_dir=projects_dir, home=home, runner=FakeRunner([]))
    save_ui_text(jobs, "demo", MAPPED + "\nMine.\n", read_ui_text(jobs, "demo").etag)
    runner, _ = plan()
    assert len(runner.calls) == 1 and "Mine." in runner.calls[0][0]

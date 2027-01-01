"""A feature's design run, its plan and its approval, from the approved spec on ``main``."""

import json
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.git import remove_path
from spoolhq.services.planner import (
    PlannerError,
    PlanOverview,
    add_feature,
    approve_plan,
    edit_feature,
    plan_overview,
)
from spoolhq.services.planner.ui_claims import RECORD_FILE
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import PlanJobs
from spoolhq.services.runs import EventKind, Run, RunRegistry, RunStatus
from spoolhq.services.tickets import Ticket, list_tickets
from spoolhq.services.uispec import parse_ui_spec, split_spec
from tests.conftest import (
    FIXTURES_DIR,
    PNG,
    commit_file,
    design_answer,
    plan_transcript,
    run_git,
    set_identity,
)
from tests.repo_plan import confirm_now, make_repo_project

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
IMAGES = ("docs/ui/references/loans.png", "docs/ui/references/reminders.png")
SHELL, LOANS, READERS = (
    "frontend/src/app/AppShell.tsx",
    "frontend/src/pages/loans/ui/LoansPage.tsx",
    "frontend/src/pages/readers/ui/ReadersPage.tsx",
)
BRIEF = "A reader can be added by hand."
TASK = f"# Add readers\n\n{BRIEF}"
PRODUCT = "# Library\n\nReaders borrow books.\n"
DAY = date(2027, 1, 2)
CHANGED = (
    f"## Screen: readers\nroute: /readers\nstatus: changed\nsource: {READERS}\n"
    "reference: none\n\n### Today\nA list of readers.\n\n### Change\nA button adds a reader.\n"
)
FINES = "## Screen: fines\nroute: /fines\nstatus: new\nfrom: loans\nreference: none\n\nA list.\n"
NONE = "<no_screens>Only the export gets a column.</no_screens>"
SPEC_FILE = "docs/ui/spec.md"


def changes(*sections: str) -> str:
    return "<ui_changes>\n" + "\n".join(sections) + "</ui_changes>"


ANSWER = changes(CHANGED, FINES)


def planned(ticket_id: str, *screens: str, **more: Any) -> dict[str, Any]:
    return {
        "id": ticket_id,
        "title": f"Planned {ticket_id}",
        "phase": 0,
        "purpose": "Needed.",
        "depends_on": [],
        "estimate_h": 2,
        "review_required": False,
        "scope": ["Do it"],
        "done_when": [{"text": "`add(1)` returns 2", "check": "diff"}],
        "interface": [],
        "screens": list(screens),
        **more,
    }


PLAN = [planned("T03", "readers", "fines")]


def ticket_file(ticket_id: str, status: str, more: str = "") -> str:
    return (
        f"---\nid: {ticket_id}\ntitle: Old {ticket_id}\nphase: 0\nstatus: {status}\n"
        f"estimate_h: 1\n{more}---\n\n## Done when\n\n- [ ] x\n"
    )


class Library:
    """``demo`` with an approved UI spec and the code of its screens."""

    def __init__(self, workspace: Path, repo: Path, projects: Path, home: Path, tmp: Path) -> None:
        self.workspace, self.repo, self.projects = workspace, repo, projects
        self.home, self.tmp = home, tmp
        self.registry = RunRegistry("test-instance")
        self.count = 0
        self.lines: list[str] = []

    @property
    def draft(self) -> Path:
        return self.workspace / "UI.md"

    def commit_spec(self, text: str = EXAMPLE) -> None:
        spec = parse_ui_spec(text, reachable=()).spec
        assert spec is not None
        for path, content in split_spec(spec, {}).items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(content, encoding="utf-8", newline="\n")
        run_git(self.repo, "add", "--", "docs/ui")
        run_git(self.repo, "commit", "--quiet", "--no-verify", "-m", "spec")

    def plan(
        self,
        *answers: str,
        tickets: list[dict[str, Any]] | None = None,
        feature: str | None = "F01",
        reads: tuple[str, ...] = (),
        spec: str = TASK,
        during: Callable[[PlanJobs, int], None] | None = None,
    ) -> tuple[FakeRunner, Run]:
        """Plan the feature, with one run per design answer and then the planner's. ``during``
        is called as each of them starts, with its number."""
        files = []
        last = [] if tickets == [] else [{"tickets": tickets or PLAN}]
        for answer in [*answers, *last]:
            self.count += 1
            path = self.tmp / f"a{self.count}.jsonl"
            files.append(plan_transcript(path, answer, spec=spec, reads=reads))

        class Runner(FakeRunner):
            def run(self, *args: Any, **kwargs: Any) -> Any:
                if during is not None:
                    during(jobs, len(self.calls) + 1)
                return super().run(*args, **kwargs)

        runner = Runner(files)
        jobs = PlanJobs(self.registry, projects_dir=self.projects, home=self.home, runner=runner)
        started = jobs.start("demo", feature=feature)
        jobs.wait("demo", 30)
        log = self.registry.get("demo").run_log
        events = log.events_since(0, started.id)
        self.lines = [e.payload["text"] for e in events if e.kind is EventKind.RUN_PHASE]
        return runner, log.get_run(started.id)

    def record(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads((self.workspace / RECORD_FILE).read_text("utf-8"))
        return found

    def tickets(self) -> dict[str, Ticket]:
        listing = list_tickets("demo", projects_dir=self.projects)
        assert listing.invalid == []
        return {ticket.id: ticket for ticket in listing.tickets}

    def overview(self) -> PlanOverview:
        return plan_overview("demo", projects_dir=self.projects)

    def approve(self) -> None:
        approve_plan("demo", projects_dir=self.projects, report=lambda _line: None)

    def spec_files(self, at: str = "main") -> dict[str, str]:
        names = run_git(self.repo, "ls-tree", "-r", "--name-only", at, "docs/ui").splitlines()
        return {n: run_git(self.repo, "show", f"{at}:{n}") for n in names if n.endswith(".md")}


def _code(repo: Path) -> None:
    for path in (SHELL, LOANS, READERS):
        commit_file(repo, path, "export {}\n", "code")
    for path in IMAGES:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_bytes(PNG)
        run_git(repo, "add", "--", path)


@pytest.fixture
def library(
    git_repo: Path, ui_project: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> Iterator[Library]:
    """The plan is on this machine: one finished ticket and one that runs."""
    set_identity(git_repo)
    _code(git_repo)
    (ui_project / "CONTEXT.md").write_text(PRODUCT, encoding="utf-8", newline="\n")
    (ui_project / "tickets").mkdir(exist_ok=True)
    for ticket_id, status in (("T01", "done"), ("T02", "running")):
        path = ui_project / "tickets" / f"{ticket_id}-old.md"
        path.write_text(ticket_file(ticket_id, status), encoding="utf-8", newline="\n")
    add_feature("demo", "Add readers", BRIEF, projects_dir=projects_dir, today=DAY)
    found = Library(ui_project, git_repo, projects_dir, home, tmp_path)
    found.commit_spec()
    yield found
    found.registry.close()


@pytest.fixture
def in_repository(
    git_repo: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> Iterator[Library]:
    """The plan is in the repository."""
    files = {
        "project.yaml": "commands: {test: just test}\n",
        "CONTEXT.md": PRODUCT,
        "tickets/T01-old.md": ticket_file("T01", "ready").replace("status: ready\n", ""),
    }
    workspace = make_repo_project(git_repo, projects_dir, files)
    _code(git_repo)
    found = Library(workspace, git_repo, projects_dir, home, tmp_path)
    found.commit_spec()
    confirm_now(projects_dir)
    add_feature("demo", "Add readers", BRIEF, projects_dir=projects_dir, today=DAY)
    yield found
    found.registry.close()


def test_from_the_brief_to_the_approval(library: Library) -> None:
    before = library.spec_files()

    runner, run = library.plan(ANSWER)

    assert run.status is RunStatus.DONE, run.reason
    design, planner = (prompt for prompt, _ in runner.calls)
    assert "<present_spec>" in design and TASK in design and "Readers borrow books." in design
    assert runner.calls[0][1].images == ()  # the spec uses both
    summary = (
        "UI spec: 1 screen changed, 1 new, 2 unchanged, 2 without an image, "
        "2 changes since the last spec"
    )
    assert f"design run finished: {summary}" in library.lines
    assert "- loans: /loans, is there already" in planner and "A button adds a reader." in planner
    assert "An overdue loan gets" not in planner

    record = library.record()
    sha = run_git(library.repo, "rev-parse", "main").strip()
    assert (record["feature"]["feature"], record["feature"]["commit"]) == ("F01", sha)
    plan = json.loads((library.workspace / ".spoolhq/plan.json").read_text("utf-8"))
    assert plan["ui_spec"]["feature"] == record["feature"]
    assert record["feature"]["screens"] == ["readers", "fines"] and not record["feature"]["shell"]

    # Old screens with work in their status are nobody's work now.
    overview = library.overview()
    assert overview.problems == ()
    codes = {warning.code for warning in overview.warnings}
    assert not codes & {"uncovered_screens", "ui_shell", "ui_spec_edited"}

    library.approve()
    after = library.spec_files()
    assert {path for path in after if before.get(path) != after[path]} == {
        SPEC_FILE,
        "docs/ui/screens/readers.md",
        "docs/ui/screens/fines.md",
    }


def add_image(library: Library, name: str) -> str:
    path = library.repo / "docs/ui/references" / name
    path.write_bytes(PNG)
    run_git(library.repo, "add", "--", str(path))
    run_git(library.repo, "commit", "--quiet", "--no-verify", "-m", name)
    return path.relative_to(library.repo).as_posix()


@pytest.mark.parametrize("has_spec", [True, False])
def test_the_images_of_other_features_are_not_sent(library: Library, has_spec: bool) -> None:
    if not has_spec:
        run_git(library.repo, "rm", "-r", "--quiet", "docs/ui/spec.md", "docs/ui/screens")
        run_git(library.repo, "commit", "--quiet", "--no-verify", "-m", "no spec")
    old = [] if has_spec else list(IMAGES)  # the spec uses both
    mine = [add_image(library, n) for n in ("F01-a.png", "F01x.png", "F1-x.png", "f02-x.png")]
    mine.append(add_image(library, "list.png"))
    other = [add_image(library, n) for n in ("F02-a.png", "F010-a.png", "F99-nobody.png")]

    runner, _ = library.plan("Nothing.", "Nothing.", tickets=[])

    sent = {path.relative_to(library.repo).as_posix() for path in runner.calls[0][1].images}
    assert sent == {*mine, *old} and not sent & {*other}
    assert not any(name in runner.calls[0][0] for name in other)


def test_an_image_of_another_feature_is_not_an_unused_one(library: Library) -> None:
    add_image(library, "F02-a.png")
    _, run = library.plan(ANSWER)
    assert run.status is RunStatus.DONE, run.reason
    assert not any("unused image" in line for line in library.lines)
    assert not any("unused image" in w.message for w in library.overview().warnings)


def test_the_run_records_what_it_planned(library: Library) -> None:
    jobs = PlanJobs(library.registry, projects_dir=library.projects, home=library.home)

    def planned_last() -> str | None:
        latest = jobs.latest("demo")
        assert latest is not None
        return latest.feature

    library.plan("Nothing.", "Nothing.", tickets=[])
    assert planned_last() == "F01"  # a failed one too, so that Retry can ask for it again
    log = library.registry.get("demo").run_log
    log.start_plan_run(planner=True)  # the whole product, and every run from before T143
    assert planned_last() is None


def test_a_plan_in_the_repository(in_repository: Library) -> None:
    library = in_repository
    before = library.spec_files()
    _, run = library.plan(ANSWER, tickets=[planned("T02", "readers", "fines")])
    assert run.status is RunStatus.DONE, run.reason
    library.approve()
    after = library.spec_files()
    assert after["docs/ui/screens/loans.md"] == before["docs/ui/screens/loans.md"]
    assert "A button adds a reader." in after["docs/ui/screens/readers.md"]


@pytest.mark.parametrize("place", ["library", "in_repository"])
def test_a_spec_that_changed_since_stops_the_approval(
    place: str, request: pytest.FixtureRequest
) -> None:
    library: Library = request.getfixturevalue(place)
    number = "T03" if place == "library" else "T02"
    library.plan(ANSWER, tickets=[planned(number, "readers", "fines")])
    commit_file(
        library.repo,
        "docs/ui/screens/loans.md",
        library.spec_files()["docs/ui/screens/loans.md"] + "\nMine.\n",
        "mine",
    )
    message = "The UI spec changed since F01 was planned. Plan it again"
    assert message in [problem.message for problem in library.overview().problems]
    before = library.spec_files()
    with pytest.raises(PlannerError, match=message):
        library.approve()
    assert library.spec_files() == before and library.tickets()[number].meta.status == "draft"


def test_the_shell_of_a_feature_is_asked_for_and_old_work_is_not(library: Library) -> None:
    shell = EXAMPLE[EXAMPLE.index("## Shell") : EXAMPLE.index("## Tokens")]
    shell = shell.replace("Reminders, after Readers", "Fines")
    answer = changes(shell, CHANGED)
    tickets = [planned("T03", "readers", "loans")]
    runner, run = library.plan(answer, answer, tickets=tickets)
    assert run.status is RunStatus.BLOCKED  # replayed: the second design answer is no plan
    wrong = "the app shell is changed, but no ticket builds it"
    assert any(wrong in prompt for prompt, _ in runner.calls[1:]) or wrong in (run.reason or "")

    tickets[0]["ui_shell"] = True
    library.plan(tickets=tickets)
    meta = library.tickets()["T03"].meta
    # Loans is `changed` in the spec, but not this feature's: the ticket loses it.
    assert (meta.screens, meta.ui_shell) == (["readers"], True)
    assert not {"ui_shell", "uncovered_screens"} & {w.code for w in library.overview().warnings}


def test_a_feature_without_screens(library: Library) -> None:
    runner, run = library.plan(NONE, tickets=[planned("T03", "readers")])

    assert run.status is RunStatus.DONE, run.reason
    assert "design run finished: no screens: Only the export gets a column." in library.lines
    assert "<ui_spec>" not in runner.calls[1][0]
    assert library.tickets()["T03"].meta.screens == []
    plan = json.loads((library.workspace / ".spoolhq/plan.json").read_text("utf-8"))
    assert "ui_spec" not in plan and not library.draft.exists()
    assert "ui_spec" not in {warning.code for warning in library.overview().warnings}
    tip = run_git(library.repo, "rev-parse", "main")
    library.approve()
    assert run_git(library.repo, "rev-parse", "main") == tip


def test_a_draft_that_lies_there_says_nothing_about_a_feature_without_screens(
    library: Library,
) -> None:
    library.plan(ANSWER)
    edit_brief(library, "Another text.")
    library.plan(NONE, tickets=[planned("T03")])
    assert library.draft.exists()
    assert "ui_spec" not in {warning.code for warning in library.overview().warnings}
    assert library.overview().ui_commit is None


def test_a_second_attempt_gets_the_errors(library: Library) -> None:
    runner, run = library.plan(changes(CHANGED.replace("status: changed", "status: new")), ANSWER)
    assert run.status is RunStatus.DONE, run.reason
    first, second, _ = (prompt for prompt, _ in runner.calls)
    assert "the present spec has it" not in first and "the present spec has it" in second


def test_two_wrong_answers_write_nothing(library: Library) -> None:
    runner, run = library.plan("Nothing.", "Nothing.", tickets=[])
    assert run.status is RunStatus.BLOCKED and len(runner.calls) == 2
    assert not library.draft.exists() and not (library.workspace / RECORD_FILE).exists()


def test_a_screen_in_work_stops_without_a_second_attempt(library: Library) -> None:
    path = library.workspace / "tickets" / "T02-old.md"
    path.write_text(ticket_file("T02", "running", "screens: [readers]\n"), encoding="utf-8")
    runner, run = library.plan(ANSWER, tickets=[])
    assert (
        len(runner.calls) == 1
        and '{"screen": "readers", "tickets": ["T02"]}' in (runner.calls[0][0])
    )
    assert run.status is RunStatus.BLOCKED and run.reason is not None
    stop = "F01 changes the screen 'readers', which T02 still builds. Plan F01 once T02 is done"
    assert stop in run.reason
    assert not library.draft.exists() and not (library.workspace / RECORD_FILE).exists()


def test_a_fresh_clone_plans_like_the_first_machine(library: Library) -> None:
    first, _ = library.plan(ANSWER)
    draft = library.draft.read_bytes()
    library.draft.unlink()
    (library.workspace / RECORD_FILE).unlink()
    clone = library.tmp / "clone"
    run_git(library.tmp, "clone", "--quiet", str(library.repo), str(clone))
    remove_path(library.repo)  # git's files are read-only, which stops rmtree on Windows
    clone.rename(library.repo)

    second, run = library.plan(ANSWER)

    assert run.status is RunStatus.DONE, run.reason
    assert second.calls[0][0] == first.calls[0][0] and library.draft.read_bytes() == draft


# --- what it starts from ----------------------------------------------------------------


def whole(library: Library) -> tuple[FakeRunner, Run]:
    """A run that writes the whole spec, which the planner then builds as for a product."""
    images = [{"file": image, "shows": "x", "unused": None} for image in IMAGES]
    built = [planned("T03", "loans", "reminders", ui_shell=True)]
    runner, run = library.plan(design_answer(EXAMPLE, images), tickets=built, reads=IMAGES)
    assert run.status is RunStatus.DONE, run.reason
    assert "<present_spec>" not in runner.calls[0][0]
    assert [path.name for path in runner.calls[0][1].images] == ["loans.png", "reminders.png"]
    assert library.record()["feature"]["screens"] is None
    assert library.tickets()["T03"].meta.screens == ["loans", "reminders"]
    return runner, run


def test_without_a_spec_the_whole_one_is_written(library: Library) -> None:
    run_git(library.repo, "rm", "-r", "--quiet", SPEC_FILE, "docs/ui/screens")
    run_git(library.repo, "commit", "--quiet", "--no-verify", "-m", "none")
    whole(library)
    assert not any("can't be used" in line for line in library.lines)
    library.approve()
    assert "docs/ui/screens/reminders.md" in library.spec_files()


def test_a_damaged_spec_file_says_why_the_whole_one_is_written(library: Library) -> None:
    text = library.spec_files()[SPEC_FILE].replace("## Shell\nstatus: changed", "## Shell\nx: y")
    commit_file(library.repo, SPEC_FILE, text, "damaged")
    whole(library)
    [note] = [line for line in library.lines if "can't be used" in line]
    assert note.startswith("the UI spec on main can't be used, so the whole one is written: Shell")


def test_one_damaged_screen_is_written_again(library: Library) -> None:
    path = "docs/ui/screens/readers.md"
    text = library.spec_files()[path].replace("status: existing", "status: maybe")
    commit_file(library.repo, path, text, "damaged")
    runner, run = library.plan(changes(FINES), ANSWER)
    design = runner.calls[0][0]
    assert f'{{"screen": "readers", "reason": "{path}: ' in design
    assert '{"id": "readers", "unusable": true}' in design
    assert "'readers': is in <write_again>" in runner.calls[1][0]
    assert run.status is RunStatus.DONE, run.reason
    library.approve()
    assert "A button adds" in library.spec_files()[path]


def test_a_screen_whose_source_was_moved(library: Library) -> None:
    moved = "frontend/src/pages/people/PeoplePage.tsx"
    commit_file(library.repo, moved, "export {}\n", "moved")
    run_git(library.repo, "rm", "--quiet", READERS)
    run_git(library.repo, "commit", "--quiet", "--no-verify", "-m", "moved")
    runner, run = library.plan(changes(CHANGED.replace(READERS, moved), FINES))
    assert '"screen": "readers"' in runner.calls[0][0] and READERS in runner.calls[0][0]
    assert run.status is RunStatus.DONE, run.reason


def test_the_users_own_change_is_the_present_spec(library: Library) -> None:
    path = "docs/ui/screens/loans.md"
    mine = library.spec_files()[path].replace("An overdue loan gets", "  Every late loan gets")
    commit_file(library.repo, path, mine + "\n\n", "mine")
    runner, _ = library.plan(ANSWER)
    assert "  Every late loan gets" in runner.calls[0][0]
    library.approve()
    assert library.spec_files()[path] == mine + "\n\n"


# --- planned again ----------------------------------------------------------------------


def edit_brief(library: Library, text: str) -> None:
    edit_feature("demo", "F01", f"# Add readers\n\n{text}\n", projects_dir=library.projects)


def test_nothing_changed_needs_no_second_run(library: Library) -> None:
    library.plan(ANSWER)
    runner, run = library.plan()
    assert len(runner.calls) == 1 and "<ui_spec>" in runner.calls[0][0]
    assert run.status is RunStatus.DONE and not any("design run" in x for x in library.lines)


@pytest.mark.parametrize("what", ["brief", "product", "spec", "in work"])
def test_a_changed_input_runs_it_again(library: Library, what: str) -> None:
    library.plan(ANSWER)
    if what == "brief":
        edit_brief(library, "Another text.")
    elif what == "product":
        (library.workspace / "CONTEXT.md").write_text("# Other\n\nX.\n", encoding="utf-8")
    elif what == "spec":
        text = library.spec_files()["docs/ui/screens/loans.md"]
        commit_file(library.repo, "docs/ui/screens/loans.md", text + "\nMine.\n", "mine")
    else:
        path = library.workspace / "tickets" / "T02-old.md"
        path.write_text(ticket_file("T02", "running", "screens: [loans]\n"), encoding="utf-8")
    runner, run = library.plan(ANSWER)
    assert len(runner.calls) == 2 and run.status is RunStatus.DONE, run.reason


def test_an_edited_draft_is_used_with_what_the_user_changed(library: Library) -> None:
    library.plan(ANSWER)
    text = library.draft.read_text("utf-8").replace("An overdue loan gets", "Every loan gets")
    library.draft.write_text(text, encoding="utf-8", newline="\n")
    runner, run = library.plan(tickets=[planned("T03", "readers", "fines", "loans")])
    assert run.status is RunStatus.DONE, run.reason
    assert len(runner.calls) == 1 and "Every loan gets" in runner.calls[0][0]
    assert library.tickets()["T03"].meta.screens == ["readers", "fines", "loans"]
    library.approve()
    assert "Every loan gets" in library.spec_files()["docs/ui/screens/loans.md"]


def test_an_edited_draft_of_an_older_spec_stops(library: Library) -> None:
    library.plan(ANSWER)
    edited = library.draft.read_text("utf-8").replace("A list.", "My list.")
    library.draft.write_text(edited, encoding="utf-8", newline="\n")
    commit_file(library.repo, "docs/ui/screens/loans.md", "gone\n", "mine")
    runner, run = library.plan(tickets=[])
    assert runner.calls == [] and run.reason is not None
    assert "the UI spec on main changed since it was written" in run.reason
    assert library.draft.read_text("utf-8") == edited


# --- the draft of another plan ----------------------------------------------------------


def test_the_users_changes_in_another_draft_are_never_overwritten(library: Library) -> None:
    library.draft.write_text("Mine.\n", encoding="utf-8")
    runner, run = library.plan(tickets=[])
    assert runner.calls == [] and run.reason is not None
    assert "has your changes for the whole product" in run.reason
    assert library.draft.read_text("utf-8") == "Mine.\n"


def test_an_edited_draft_that_was_approved_is_no_obstacle(library: Library) -> None:
    library.plan(ANSWER)
    edited = library.draft.read_text("utf-8").replace("A list.", "My list.")
    library.draft.write_text(edited, encoding="utf-8", newline="\n")
    library.plan()
    library.approve()
    add_feature("demo", "Fines", "A fine can be paid.", projects_dir=library.projects, today=DAY)
    later = FINES.replace("new\nfrom: loans", "changed\nsource: x.tsx")
    commit_file(library.repo, "x.tsx", "export {}\n", "built")
    path = library.workspace / "tickets"
    for ticket in path.glob("T0[23]-*.md"):
        text = ticket.read_text("utf-8")
        for status in ("ready", "running"):
            text = text.replace(f"status: {status}", "status: done")
        ticket.write_text(text, encoding="utf-8", newline="\n")
    later = later.replace("A list.", "### Today\nA list.\n\n### Change\nA Pay button.")
    _, run = library.plan(changes(later), tickets=[planned("T04", "fines")], feature="F02")
    assert run.status is RunStatus.DONE, run.reason
    assert library.record()["feature"]["feature"] == "F02"


def test_switched_off_a_feature_has_no_design_run(library: Library) -> None:
    settings = load_project("demo", projects_dir=library.projects)
    settings.context.ui_spec = False
    save_project(settings, projects_dir=library.projects)
    runner, run = library.plan()
    assert len(runner.calls) == 1 and run.status is RunStatus.DONE, run.reason

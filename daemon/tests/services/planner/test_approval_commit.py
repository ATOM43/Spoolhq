"""Approving a plan that lives in the repository: one commit, all or nothing (T137). With and
without a local bare repository that stands in for GitHub."""

import itertools
import json
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

from spoolhq.services.git import direct, own
from spoolhq.services.planner import (
    PlannerError,
    add_feature,
    approval_commit,
    approve_plan,
    edit_feature,
    get_feature,
)
from spoolhq.services.planner.approval_commit import id_ranges
from spoolhq.services.projects import (
    committed,
    load_project,
    save_spec,
    spec_text,
    template_description,
)
from spoolhq.services.scheduler import edit_ticket
from spoolhq.services.stack import read_setup
from spoolhq.services.stack.choice import Choice, code_to_set_up, write_choice
from spoolhq.services.stack.new_stack import NewStack
from spoolhq.services.tickets import TicketError, list_tickets, load_ticket
from spoolhq.services.uispec import SPEC_FILE
from tests.conftest import (
    CODE,
    GITHUB_URL,
    PNG,
    REFERENCES,
    UI_SPEC,
    make_github_remote,
    push_elsewhere,
    run_git,
    write_code,
    write_hook,
)
from tests.repo_plan import (
    SPEC,
    local_settings,
    make_repo_project,
    snapshot,
    ticket_text,
    write_local,
)

pytestmark = pytest.mark.integration

EVIL = '"Greet\\nCo-authored-by: Eve <eve@example.invalid>"'
STATE = Path(".spoolhq") / "ticket-state.json"
APPROVED = "docs: approve T01, T02"
IMAGES, TEMPLATE = "docs: add UI reference images", "chore: generate from fixture"


@dataclass(frozen=True)
class World:
    repo: Path
    workspace: Path
    projects_dir: Path
    bare: Path | None

    def git(self, *args: str) -> str:
        return run_git(self.repo, *args).strip()

    def head(self) -> str:
        return self.git("rev-parse", "main")

    def subjects(self) -> list[str]:
        """On ``main`` since the project was made, newest first; the remote has the same."""
        found = self.git("log", "--format=%s", "main").splitlines()
        if self.bare is not None:
            there = run_git(self.bare, "log", "--format=%s", "main").splitlines()
            assert there == found
        return found[:-2]

    def state(self) -> object:
        """Everything a refused approval leaves as it was."""
        there = run_git(self.bare, "rev-parse", "main") if self.bare else None
        index = self.git("ls-files", "-s"), self.git("status", "--porcelain", "-uall")
        return snapshot(self.workspace, self.repo), self.head(), index, there

    def approve(self) -> tuple[str, ...]:
        return approve_plan("demo", projects_dir=self.projects_dir)

    def tickets(self) -> dict[str, tuple[str, str | None]]:
        listing = list_tickets("demo", projects_dir=self.projects_dir)
        assert listing.invalid == []
        assert all(ticket.approved for ticket in listing.tickets)
        return {t.id: (t.meta.status, t.meta.tracker_ref) for t in listing.tickets}

    def show(self, path: str) -> str:
        return run_git(self.repo, "show", f"main:.spoolhq/{path}")

    def push(self, files: Mapping[str, str]) -> None:
        """A teammate's change to the plan."""
        assert self.bare is not None
        for name, text in files.items():
            push_elsewhere(self.bare, self.bare.parent / "mate", f".spoolhq/{name}", text.rstrip())


def write_draft(workspace: Path, ticket_id: str, extra: str = "") -> None:
    text = ticket_text(ticket_id, extra=f"status: draft\n{extra}")
    path = workspace / "tickets" / f"{ticket_id}-greet.md"
    path.write_text(text, encoding="utf-8", newline="\n")


# Only for a test that needs one of the two; a skip would fail CI (tests/skips.py).
GITHUB = pytest.mark.parametrize("world", ["github"], indirect=True)
LOCAL = pytest.mark.parametrize("world", ["local"], indirect=True)


@pytest.fixture(params=["local", "github"])
def world(
    request: pytest.FixtureRequest,
    git_repo: Path,
    projects_dir: Path,
    tmp_path: Path,
) -> World:
    """An empty plan in the repository, with a drafted spec and two drafts."""
    workspace = make_repo_project(git_repo, projects_dir, {"project.yaml": ""})
    bare = None
    if request.param == "github":
        bare = make_github_remote(git_repo, tmp_path / "remote.git")
        write_local(workspace, local_settings(git_repo, git={"remote": GITHUB_URL}))
    save_spec("demo", SPEC, projects_dir=projects_dir)
    write_draft(workspace, "T01", "tracker_ref: task-1\n")
    write_draft(workspace, "T02")
    return World(git_repo, workspace, projects_dir, bare)


def with_ui(world: World, **more: object) -> None:
    """The drafts are of a plan with a UI spec, and there is a new screenshot."""
    plan = world.workspace / ".spoolhq" / "plan.json"
    plan.parent.mkdir(exist_ok=True)
    plan.write_text(json.dumps({"tickets": {}, "ui_spec": {"done": []}, **more}), "utf-8")
    (world.workspace / "UI.md").write_text(UI_SPEC, encoding="utf-8", newline="\n")
    image = world.repo / REFERENCES / "new.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(PNG)


BRIEF = "features/F01-greetings.md"
FOR_F01 = f"{APPROVED} for F01"


def with_feature(world: World) -> dict[str, object]:
    """The two drafts are of a feature; what ``plan.json`` says about it."""
    brief = add_feature("demo", "Greetings", "Say hello.", projects_dir=world.projects_dir)
    write_draft(world.workspace, "T01", "feature: F01\ntracker_ref: task-1\n")
    write_draft(world.workspace, "T02", "feature: F01\n")
    feature = {"id": brief.id, "brief": brief.digest}
    plan = world.workspace / ".spoolhq" / "plan.json"
    plan.parent.mkdir(exist_ok=True)
    plan.write_text(json.dumps({"tickets": {}, "feature": feature}), encoding="utf-8")
    return {"feature": feature}


def with_template(world: World) -> None:
    choice = Choice(template="fixture", version="1", reason="It fits", inputs="x")
    write_choice(world.workspace, choice)


# --- one commit ---------------------------------------------------------------------------


def test_approval_is_one_commit_and_a_second_clone_has_the_same_plan(
    world: World, tmp_path: Path
) -> None:
    path = world.workspace / "tickets" / "T02-greet.md"
    text = path.read_text(encoding="utf-8").replace("title: Greet T02", f"title: {EVIL}")
    path.write_text(text, encoding="utf-8", newline="\n")
    assert world.approve() == ("T01", "T02")
    assert world.git("log", "-1", "--format=%B", "main") == APPROVED  # none of the title
    assert world.subjects() == [APPROVED]
    assert world.git("status", "--porcelain") == ""
    assert world.git("diff", "--name-only", "main^", "main").splitlines() == [
        ".spoolhq/CONTEXT.md",
        ".spoolhq/tickets/T01-greet.md",
        ".spoolhq/tickets/T02-greet.md",
    ]
    assert world.show("CONTEXT.md") == SPEC
    for name in ("T01", "T02"):
        committed_text = world.show(f"tickets/{name}-greet.md")
        assert "status" not in committed_text and "task-1" not in committed_text
    assert world.tickets() == {"T01": ("ready", "task-1"), "T02": ("ready", None)}
    assert list((world.workspace / "tickets").iterdir()) == []
    assert not (world.workspace / "CONTEXT.md").exists()

    clone = tmp_path / "clone"
    run_git(tmp_path, "clone", "--quiet", str(world.bare or world.repo), str(clone))
    mate = make_mate(clone, world.projects_dir)
    assert mate == {
        t.id: t.source for t in list_tickets("demo", projects_dir=world.projects_dir).tickets
    }
    assert spec_text("mate", projects_dir=world.projects_dir) == SPEC
    with pytest.raises(PlannerError, match="nothing to approve"):
        world.approve()
    assert world.subjects() == [APPROVED]


def test_a_features_brief_goes_into_the_same_commit(world: World, tmp_path: Path) -> None:
    with_feature(world)
    text = (world.workspace / BRIEF).read_text(encoding="utf-8")
    assert world.approve() == ("T01", "T02")
    assert world.subjects() == [FOR_F01]
    assert world.git("log", "-1", "--format=%B", "main") == FOR_F01
    assert world.git("diff", "--name-only", "main^", "main").splitlines() == [
        ".spoolhq/CONTEXT.md",
        f".spoolhq/{BRIEF}",
        ".spoolhq/tickets/T01-greet.md",
        ".spoolhq/tickets/T02-greet.md",
    ]
    assert world.show(BRIEF) == text
    assert list((world.workspace / "features").iterdir()) == []

    def state(name: str) -> tuple[bool, str, tuple[str, ...]]:
        found = get_feature(name, "F01", projects_dir=world.projects_dir)
        return found.brief.committed, found.state, found.tickets

    clone = tmp_path / "clone"
    run_git(tmp_path, "clone", "--quiet", str(world.bare or world.repo), str(clone))
    make_mate(clone, world.projects_dir)
    assert state("demo") == state("mate") == (True, "open", ("T01", "T02"))
    for ticket_id in ("T01", "T02"):  # a finished ticket is its tag
        run_git(clone, "tag", f"ticket/{ticket_id}", "main")
    assert state("mate") == (True, "done", ("T01", "T02"))


@pytest.mark.parametrize(
    ("world", "why"),
    [("local", "moves"), ("github", "moves"), ("github", "push"), ("local", "changed")],
    indirect=["world"],
)
def test_a_refused_approval_leaves_the_brief(
    world: World, why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_feature(world)
    if why == "push":
        assert world.bare is not None
        write_hook(world.bare, "pre-receive", "exit 1")
    elif why == "changed":
        edit_feature("demo", "F01", "Wave.", projects_dir=world.projects_dir)
    else:

        def moving(*_args: object, **_kwargs: object) -> str:
            raise own.BranchMovedError("main moved")

        monkeypatch.setattr("spoolhq.services.projects.change.commit_files", moving)
    before = world.state()
    message = {"push": "cannot push to", "moves": "main moved 3 times"}
    with pytest.raises(PlannerError, match=message.get(why, "F01 changed since its plan")):
        world.approve()
    assert world.state() == before
    assert get_feature("demo", "F01", projects_dir=world.projects_dir).state == "draft"


@GITHUB
def test_a_teammates_brief_took_the_id(world: World) -> None:
    with_feature(world)
    mate = "---\nid: F01\ntitle: Theirs\ncreated: 2027-01-02\n---\n\nWave.\n"
    world.push({"features/F01-theirs.md": mate})
    with pytest.raises(PlannerError, match="another F01|more than one file for F01"):
        world.approve()
    assert (world.workspace / BRIEF).exists()


def make_mate(clone: Path, projects_dir: Path) -> dict[str, str]:
    """``clone`` as the project ``mate``, the way another machine opens it; its tickets."""
    from spoolhq.services.projects import init_project

    workspace = init_project("mate", clone, projects_dir=projects_dir).path
    write_local(workspace, local_settings(clone, name="mate"))
    tickets = list_tickets("mate", projects_dir=projects_dir).tickets
    assert {ticket.meta.status for ticket in tickets} == {"ready"}
    return {ticket.id: ticket.source for ticket in tickets}


def test_images_and_a_template_come_first_each_in_its_own_commit(
    world: World, builtin_fixture: str
) -> None:
    with_ui(world, template="fixture")
    with_template(world)
    before = load_project("demo", projects_dir=world.projects_dir)
    assert before.commands.test is None
    lines: list[str] = []
    approve_plan("demo", projects_dir=world.projects_dir, report=lines.append)
    plan, template, images = world.subjects()
    assert (plan, images) == (APPROVED, IMAGES) and template.startswith(TEMPLATE)
    assert [line.rpartition(" (")[0] for line in lines] == [
        f"committed 1 image from {REFERENCES}",
        "committed the plan",
    ]
    changed = world.git("diff", "--name-only", "main^", "main").splitlines()
    assert {".spoolhq/project.yaml", ".spoolhq/TEMPLATE.md", SPEC_FILE} <= set(changed)
    settings = load_project("demo", projects_dir=world.projects_dir)
    assert settings.commands.test and settings.template is not None
    assert template_description("demo", projects_dir=world.projects_dir) == world.show(
        "TEMPLATE.md"
    )
    assert not (world.workspace / "TEMPLATE.md").exists()
    assert not (world.workspace / ".spoolhq" / "stack.json").exists()
    record = json.loads((world.workspace / ".spoolhq" / "ui-spec.json").read_text("utf-8"))
    assert SPEC_FILE in record["committed"]


def test_a_new_stack_brings_its_setup_ticket(world: World) -> None:
    stack = NewStack(languages=("python",), dependencies={"python": ("rich",)}, summary="Small")
    choice = Choice(template=None, stack=stack, version="1", reason="None fits", inputs="x")
    write_choice(world.workspace, choice)
    plan = {"tickets": {}, "stack": stack.model_dump(mode="json"), "setup": "T01"}
    (world.workspace / ".spoolhq" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    write_draft(world.workspace, "T02")
    text = ticket_text("T02", depends="T01", extra="status: draft\n")
    (world.workspace / "tickets" / "T02-greet.md").write_text(text, "utf-8", newline="\n")
    world.approve()
    assert world.subjects() == [APPROVED]
    setup = read_setup(world.workspace)
    assert setup is not None and (setup.ticket, setup.languages) == ("T01", ("python",))
    assert not (world.workspace / ".spoolhq" / "setup.json").exists()
    assert load_project("demo", projects_dir=world.projects_dir).commands.test == "just test"


@pytest.mark.usefixtures("fake_programs")
def test_the_setup_of_existing_code_is_in_the_same_commit(world: World) -> None:
    write_code(world.repo, CODE)
    if world.bare is not None:
        world.git("push", "--quiet", GITHUB_URL, "main")
    settings = load_project("demo", projects_dir=world.projects_dir)
    _, code = code_to_set_up(settings)
    stack = NewStack(languages=("python",), dependencies={"python": ("ruff",)}, summary="Small")
    choice = Choice(template=None, stack=stack, code=code, version="1", reason="x", inputs="x")
    write_choice(world.workspace, choice)
    plan = {"tickets": {}, "stack": stack.model_dump(mode="json"), "setup": "T01"}
    (world.workspace / ".spoolhq" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    write_draft(world.workspace, "T02")
    text = ticket_text("T02", depends="T01", extra="status: draft\n")
    (world.workspace / "tickets" / "T02-greet.md").write_text(text, "utf-8", newline="\n")
    world.approve()
    assert world.subjects()[0] == APPROVED
    changed = world.git("show", "--name-only", "--format=", "main").splitlines()
    assert {".spoolhq/project.yaml", ".spoolhq/setup.json"} <= set(changed)
    setup = read_setup(world.workspace)
    assert setup is not None and setup.existing and setup.ticket == "T01"


@pytest.mark.parametrize(
    ("ids", "text"),
    [
        (["T04"], "T04"),
        (["T05", "T04"], "T04, T05"),
        (["T04", "T05", "T06"], "T04 to T06"),
        (["T01", "T09", "T10", "T11"], "T01, T09 to T11"),
        ([f"T{n:02d}" for n in range(1, 99, 2)], "49 tickets"),
    ],
)
def test_the_message_names_the_tickets(ids: list[str], text: str) -> None:
    assert id_ranges(ids) == text


# --- refused, and nothing changed ---------------------------------------------------------


@pytest.mark.parametrize(
    ("world", "why"),
    [
        *itertools.product(["local"], ["dirty", "moves", "files", "size"]),
        *itertools.product(["github"], ["dirty", "protected", "push", "moves", "files", "size"]),
    ],
    indirect=["world"],
)
def test_a_refused_approval_changes_nothing(
    world: World, why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    message = {
        "dirty": "uncommitted changes",
        "protected": "main is protected on GitHub, and SpoolHQ has to commit the plan there",
        "push": "cannot push to",
        "moves": "main moved 3 times while SpoolHQ was committing the plan; try again",
        "files": "has 4 files, at most 2",
        "size": "MB, at most 0 MB",
    }[why]
    if why == "dirty":
        (world.repo / "mine.txt").write_text("x", encoding="utf-8")
    elif why == "protected":
        assert world.bare is not None
        write_hook(world.bare, "pre-receive", 'echo "error: GH006: Protected branch" >&2\nexit 1')
    elif why == "push":
        assert world.bare is not None
        write_hook(world.bare, "pre-receive", "exit 1")
    elif why == "moves":

        def moving(*_args: object, **_kwargs: object) -> str:
            raise own.BranchMovedError("main moved")

        monkeypatch.setattr("spoolhq.services.projects.change.commit_files", moving)
    elif why == "files":
        monkeypatch.setattr(committed, "MAX_FILES", 2)
    else:
        monkeypatch.setattr(committed, "MAX_TOTAL_BYTES", 200)
    before = world.state()
    with pytest.raises(PlannerError, match=message):
        world.approve()
    assert world.state() == before
    load_project("demo", projects_dir=world.projects_dir)
    listing = list_tickets("demo", projects_dir=world.projects_dir)
    assert [ticket.meta.status for ticket in listing.tickets] == ["draft", "draft"]


@LOCAL  # on GitHub the template's commit stays
def test_a_failed_plan_commit_takes_the_template_back(world: World, builtin_fixture: str) -> None:
    with_ui(world, template="fixture")
    with_template(world)
    before = world.head()

    def refused(*_args: object, **_kwargs: object) -> str:
        raise own.GitError("no more disk")

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr("spoolhq.services.projects.change.commit_files", refused)
        with pytest.raises(PlannerError, match="no more disk.*images are already committed"):
            world.approve()
    assert world.subjects() == [IMAGES] and world.git("rev-parse", "main^") == before
    assert world.git("status", "--porcelain") == "" and not (world.workspace / STATE).exists()
    world.approve()
    assert [subject.partition(" fixture")[0] for subject in world.subjects()] == [
        APPROVED,
        "chore: generate from",
        IMAGES,
    ]


def test_a_gitignore_that_covers_the_plan_stops_neither_approving_nor_editing(
    world: World,
) -> None:
    (world.repo / ".gitignore").write_text(".*\n", encoding="utf-8", newline="\n")
    world.git("add", "--force", ".gitignore")
    world.git("commit", "--quiet", "-m", "chore: ignore")
    if world.bare is not None:
        world.git("push", "--quiet", str(world.bare), "main")
    assert world.approve() == ("T01", "T02")
    ticket = load_ticket("demo", "T01", projects_dir=world.projects_dir)
    meta = ticket.meta.model_copy(update={"title": "Mine"})
    edit_ticket("demo", "T01", meta, ticket.body, projects_dir=world.projects_dir)
    assert world.subjects() == ["docs: edit T01", APPROVED, "chore: ignore"]
    assert "title: Mine" in world.show("tickets/T01-greet.md")
    assert world.show("CONTEXT.md") == SPEC
    assert world.git("status", "--porcelain") == ""


# --- someone else pushed ------------------------------------------------------------------


@pytest.fixture
def shared(world: World) -> World:
    world.approve()
    return world


@GITHUB
def test_an_edit_meets_someone_elses_push(shared: World) -> None:
    def edit(title: str) -> None:
        meta = opened.meta.model_copy(update={"title": title})
        edit_ticket("demo", "T01", meta, opened.body, projects_dir=shared.projects_dir)

    opened = load_ticket("demo", "T01", projects_dir=shared.projects_dir)
    shared.push({"tickets/T02-greet.md": ticket_text("T02").replace("Greet T02", "Theirs")})
    edit("Mine")
    assert shared.subjects()[0] == "docs: edit T01"
    titles = [
        ticket.meta.title
        for ticket in list_tickets("demo", projects_dir=shared.projects_dir).tickets
    ]
    assert titles == ["Mine", "Theirs"]

    shared.push({"tickets/T01-greet.md": ticket_text("T01").replace("Greet T01", "Theirs")})
    message = (
        r"^\.spoolhq/tickets/T01-greet\.md was changed in the repository meanwhile; reload it$"
    )
    with pytest.raises(TicketError, match=message):
        edit("Mine again")
    assert load_ticket("demo", "T01", projects_dir=shared.projects_dir).meta.title == "Theirs"


@GITHUB
@pytest.mark.parametrize("name", ["T03-greet.md", "T03-other.md"])
def test_a_teammate_approved_the_same_number(shared: World, name: str) -> None:
    write_draft(shared.workspace, "T03")
    shared.push({f"tickets/{name}": ticket_text("T03").replace("hello", "goodbye")})
    before = snapshot(shared.workspace)
    message = "meanwhile; reload it" if name == "T03-greet.md" else "more than one file for T03"
    with pytest.raises(PlannerError, match=message):
        shared.approve()
    assert snapshot(shared.workspace) == before


# --- a stop at each step ------------------------------------------------------------------


STEPS: dict[str, tuple[object, str, bool]] = {
    # what is patched, and whether the stop comes after it
    "1 checks": (approval_commit, "check_change", True),
    "2 images": (approval_commit, "commit_new_images", True),
    "2 template": (approval_commit, "write_states", False),
    "3 state": (approval_commit, "write_states", True),
    "4 pushed": (direct, "_follow", False),
    "4 commit": (approval_commit, "change_plan", True),
    "5 drafts": (approval_commit, "drop_leftovers", True),
    "5 all": (approval_commit, "_clean_up", True),
}


@pytest.mark.parametrize(
    ("world", "step"),
    [
        *itertools.product(["local"], [step for step in STEPS if step != "4 pushed"]),
        *itertools.product(["github"], STEPS),
    ],
    indirect=["world"],
)
@pytest.mark.parametrize("feature", [False, True], ids=["product", "feature"])
def test_after_a_stop_approving_again_finishes_the_job(
    world: World,
    step: str,
    feature: bool,
    builtin_fixture: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A copy of every folder at the stop is what a killed process leaves behind."""
    with_ui(world, template="fixture", **(with_feature(world) if feature else {}))
    with_template(world)
    owner, name, after = STEPS[step]
    folders = [world.repo, world.projects_dir, *([world.bare] if world.bare else [])]
    copies = tmp_path / "copies"
    real: Callable[..., object] = getattr(owner, name)

    def stop(*args: object, **kwargs: object) -> object:
        result = real(*args, **kwargs) if after else None
        if not copies.exists():
            for folder in folders:
                shutil.copytree(folder, copies / folder.name, symlinks=True)
        return result if after else real(*args, **kwargs)

    monkeypatch.setattr(owner, name, stop)
    world.approve()
    done = world.git("ls-tree", "-r", "main")
    assert copies.exists()
    monkeypatch.setattr(owner, name, real)
    for folder in folders:
        folder.rename(tmp_path / f"finished-{folder.name}")
        (copies / folder.name).rename(folder)

    load_project("demo", projects_dir=world.projects_dir)
    listing = list_tickets("demo", projects_dir=world.projects_dir)
    assert listing.invalid == [] and [t.id for t in listing.tickets] == ["T01", "T02"]
    if step == "5 all" or step == "5 drafts":
        with pytest.raises(PlannerError, match="nothing to approve"):
            world.approve()
    else:
        assert world.approve() == ("T01", "T02")
    assert world.tickets() == {"T01": ("ready", "task-1"), "T02": ("ready", None)}
    assert world.git("ls-tree", "-r", "main") == done
    plan, template, images = world.subjects()  # none twice
    assert (plan, images) == (FOR_F01 if feature else APPROVED, IMAGES) and template.startswith(
        TEMPLATE
    )
    assert world.git("status", "--porcelain") == ""
    assert list((world.workspace / "tickets").iterdir()) == []
    if feature:
        assert list((world.workspace / "features").iterdir()) == []
        assert get_feature("demo", "F01", projects_dir=world.projects_dir).state == "open"


@GITHUB
def test_a_draft_that_is_another_ticket_stays_an_error(shared: World) -> None:
    text = ticket_text("T01", extra="status: draft\n") + "- [ ] It waves\n"
    (shared.workspace / "tickets" / "T01-greet.md").write_text(text, "utf-8", newline="\n")
    with pytest.raises(PlannerError, match="more than one file for T01"):
        shared.approve()


def test_only_the_tickets_of_the_plan_are_named(world: World) -> None:
    world.approve()
    for ticket_id in ("T03", "T04", "T05"):
        write_draft(world.workspace, ticket_id)
    assert world.approve() == ("T03", "T04", "T05")
    assert world.subjects() == ["docs: approve T03 to T05", APPROVED]

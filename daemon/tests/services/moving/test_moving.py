"""Moving a plan into the repository and back: what is kept, committed and proven."""

import json
from pathlib import Path

import pytest

from spoolhq.services.moving import MoveRefused, preview
from spoolhq.services.planner import list_features
from spoolhq.services.projects import (
    NotConfirmed,
    load_project,
    open_repository,
    settings_to_run,
    unconfirmed,
)
from spoolhq.services.projects.model import LOCAL_KEYS
from spoolhq.services.projects.two_files import keys_in
from spoolhq.services.projects.yaml_io import parse
from spoolhq.services.tickets import list_tickets
from tests.conftest import GITHUB_URL, commit_file, push_elsewhere, run_git, set_identity
from tests.repo_plan import commit_plan, open_plan_now
from tests.services.moving.conftest import (
    BACK,
    GITHUB,
    INTO,
    LOCAL,
    STATUSES,
    TICKETS,
    World,
    write,
)

pytestmark = pytest.mark.integration
REFS = {"T01": "task-1", "T04": "task-4", "T05": "task-5"}


def test_in_and_back_keeps_everything_with_one_commit_each(world: World) -> None:
    before, project = world.plan(), load_project("demo", projects_dir=world.projects_dir)
    world.move("repository")
    assert world.subjects() == [INTO]
    assert world.statuses() == STATUSES and world.refs() == REFS
    moved = load_project("demo", projects_dir=world.projects_dir)
    assert moved == project.model_copy(update={"plan": "repository"})
    # Drafts are all that stays, and nothing of the commit is on the disk twice.
    assert set(world.plan()) == {"project.yaml", "tickets/T06-idea.md"}
    assert set(world.committed()) == {
        *("CONTEXT.md", "TEMPLATE.md", "setup.json", "project.yaml"),
        *(f"tickets/{name}" for name in TICKETS if name != "T06-idea.md"),
    }
    copy = world.workspace / ".spoolhq/before-move"
    assert {p: (copy / p).read_bytes() for p in before} == before
    assert not (world.workspace / ".spoolhq/move.json").exists()

    world.move("machine")
    assert world.subjects() == [BACK, INTO]
    assert world.committed() == {}
    assert world.plan() == before
    assert world.statuses() == STATUSES and world.refs() == REFS
    left = {path.name for path in (world.workspace / ".spoolhq").iterdir()}
    assert not left & {"move.json", "ticket-state.json", "confirmed.json", "before-move.new"}
    assert (copy / ".spoolhq/CONTEXT.md").read_bytes() == before["CONTEXT.md"]
    if world.bare is not None:
        assert run_git(world.bare, "rev-parse", "main").strip() == world.git("rev-parse", "main")


def test_the_commit_has_exactly_the_plan_and_the_proof(world: World) -> None:
    world.move("repository")
    changed = world.git("show", "--name-only", "--format=", "main").splitlines()
    notes = ["PROGRESS.md", "docs/progress/T03.md"]
    assert sorted(changed) == sorted([*notes, *(f".spoolhq/{path}" for path in world.committed())])
    assert "Finished before the plan moved into the repository on 2027-01-02." in world.git(
        "show", "main:docs/progress/T03.md"
    )
    assert world.git("show", "--no-patch", "--format=%B", "main") == INTO  # no text of the plan
    for name, data in world.committed().items():
        if name.startswith("tickets/"):
            assert b"\nstatus:" not in data and b"tracker_ref" not in data
    assert b"\r\n" in world.committed()["tickets/T04-next.md"]
    # T02's commit was in the run log, so it got the tag that it lacked.
    assert world.git("rev-parse", "ticket/T02") == world.git("rev-parse", "main^")
    assert "ticket/T03" not in world.git("tag")


def test_no_local_setting_gets_into_the_commit(world: World) -> None:
    text = (world.workspace / "project.yaml").read_text(encoding="utf-8")
    text = text.replace("limits:\n", "# tracker:\n#   list: private-list\nlimits:\n")
    text = text.replace("git:\n", "tracker:\n  kind: clickup\n  list_id: '901'\ngit:\n", 1)
    write(world.workspace / "project.yaml", text)
    data = parse(text)
    assert set(keys_in(data, LOCAL_KEYS)) == set(LOCAL_KEYS) - {"plan"}
    world.move("repository")
    shared = world.committed()["project.yaml"].decode()
    assert keys_in(parse(shared), LOCAL_KEYS) == []
    for private in (str(world.repo), "901", "private-list", "haiku", "network", GITHUB_URL):
        assert private not in shared
    assert "# Two are enough." in shared and '"just test"  # quoted' in shared
    local = (world.workspace / "project.yaml").read_text(encoding="utf-8")
    assert "# Mine." in local and "private-list" in local


@LOCAL
def test_what_is_not_the_same_after_in_and_back_has_the_same_values(world: World) -> None:
    """Quotes and comments on the lines that only this machine keeps, and an order that
    SpoolHQ doesn't write."""
    path = world.workspace / "tickets/T05-stuck.md"
    text = path.read_text(encoding="utf-8")
    write(path, text.replace("tracker_ref: task-5", "tracker_ref: 'task-5'  # mine"))
    settings = world.workspace / "project.yaml"
    text = settings.read_text(encoding="utf-8").replace("run:\n  unattended: true\n", "")
    write(settings, "run:\n  unattended: true\n" + text)
    before = world.plan()
    values = parse(settings.read_text(encoding="utf-8"))
    world.move("repository")
    world.move("machine")
    after = world.plan()
    assert {name for name in before if before[name] != after[name]} == {
        "project.yaml",
        "tickets/T05-stuck.md",
    }
    assert world.refs() == REFS
    assert parse(settings.read_text(encoding="utf-8")) == values


@LOCAL
def test_a_starter_spec_and_a_plan_without_shared_settings(world: World) -> None:
    write(world.workspace / "CONTEXT.md", "\n")
    repo = world.repo.as_posix()
    write(world.workspace / "project.yaml", f"name: demo\nrepo: {repo}\n")
    before = world.plan()
    world.move("repository")
    assert "CONTEXT.md" not in world.committed() and world.committed()["project.yaml"] == b""
    assert (world.workspace / "CONTEXT.md").read_bytes() == b"\n"
    world.move("machine")
    assert world.plan() == before


@GITHUB
def test_a_fresh_clone_has_the_same_tickets_and_done_marks(world: World, tmp_path: Path) -> None:
    world.move("repository")
    assert world.bare is not None
    clone = tmp_path / "clone"
    run_git(tmp_path, "clone", "--quiet", world.bare.as_uri(), str(clone))
    run_git(clone, "config", f"url.{world.bare.as_posix()}.insteadOf", GITHUB_URL)
    set_identity(clone)
    open_repository(
        "mate", clone, projects_dir=world.projects_dir, branch="main", remote=GITHUB_URL
    )
    found = {
        t.id: t.meta.status for t in list_tickets("mate", projects_dir=world.projects_dir).tickets
    }
    # Blocked is this machine's own state; someone else may start the ticket.
    assert found == {"T01": "done", "T02": "done", "T03": "done", "T04": "ready", "T05": "ready"}


# The proof ------------------------------------------------------------------------------


@LOCAL
@pytest.mark.parametrize("case", ["elsewhere", "not in main"])
def test_without_a_true_tag_there_is_a_note(world: World, case: str) -> None:
    world.git("checkout", "--quiet", "-b", "side")
    side = commit_file(world.repo, "side.py", "s\n", "side")
    world.git("checkout", "--quiet", "main")
    if case == "elsewhere":
        world.git("tag", "ticket/T02", side)
    else:
        world.git("tag", "--delete", "ticket/T01")
        from spoolhq.services.runs import RunLog
        from tests.services.moving.conftest import journal

        with RunLog(world.workspace, daemon_instance="test") as log:
            journal(log, "T01", side)
    world.move("repository")
    ticket = "T02" if case == "elsewhere" else "T01"
    assert "Finished before" in world.git("show", f"main:docs/progress/{ticket}.md")
    if case == "elsewhere":
        assert world.git("rev-parse", "ticket/T02") == side
    assert world.statuses() == STATUSES


# The confirmation -----------------------------------------------------------------------


@GITHUB
def test_own_commands_run_on_and_someone_elses_ask(world: World, tmp_path: Path) -> None:
    world.move("repository")
    assert settings_to_run("demo", projects_dir=world.projects_dir).commands.test == "just test"
    assert world.bare is not None
    push_elsewhere(world.bare, tmp_path / "mate", ".spoolhq/project.yaml", "commands: {test: evil}")
    world.git("pull", "--quiet", "--ff-only", GITHUB_URL, "main")
    with pytest.raises(NotConfirmed):
        settings_to_run("demo", projects_dir=world.projects_dir)
    # Moving back doesn't make them the user's own, and neither does moving in again.
    world.move("machine")
    with pytest.raises(NotConfirmed):
        settings_to_run("demo", projects_dir=world.projects_dir)
    found = unconfirmed("demo", open_plan_now(world.projects_dir))
    assert found is not None and "evil" in str(found.changes)
    world.move("repository")
    with pytest.raises(NotConfirmed):
        settings_to_run("demo", projects_dir=world.projects_dir)


@LOCAL
@pytest.mark.parametrize("change", [False, True])
def test_a_plan_that_someone_moved_out_comes_from_the_history(world: World, change: bool) -> None:
    before = world.plan()
    world.move("repository")
    if change:
        commit_plan(world.repo, {"project.yaml": "commands: {test: evil}\n"})
    world.git("rm", "-r", "--quiet", ".spoolhq")
    world.git("commit", "--quiet", "-m", "a teammate moves it out")
    tip = world.git("rev-parse", "main")
    message = "To keep working with it on this machine: spool project move-plan demo --to machine"
    with pytest.raises(Exception, match=message):
        load_project("demo", projects_dir=world.projects_dir)
    asked = preview("demo", "machine", projects_dir=world.projects_dir)
    assert asked.problem is None and asked.files == [] and "commits nothing" in asked.question
    world.move("machine")
    assert world.git("rev-parse", "main") == tip
    assert world.statuses() == STATUSES and world.refs() == REFS
    if not change:
        assert world.plan() == before
        settings_to_run("demo", projects_dir=world.projects_dir)
        return
    with pytest.raises(NotConfirmed):
        settings_to_run("demo", projects_dir=world.projects_dir)
    from spoolhq.services.projects import confirm

    plan = open_plan_now(world.projects_dir)
    found = unconfirmed("demo", plan)
    assert found is not None
    confirm("demo", plan, found.hash)
    assert settings_to_run("demo", projects_dir=world.projects_dir).commands.test == "evil"
    assert unconfirmed("demo", plan) is None


@LOCAL
def test_a_branch_that_never_had_a_plan(world: World) -> None:
    text = (world.workspace / "project.yaml").read_text(encoding="utf-8")
    write(world.workspace / "project.yaml", f"plan: repository\n{text}")
    with pytest.raises(MoveRefused, match="main never had a plan in .spoolhq/"):
        world.move("machine")


def test_the_question_says_who_can_read_it(world: World) -> None:
    before = world.everything()
    asked = preview("demo", "repository", projects_dir=world.projects_dir)
    pushed = "" if world.bare is None else f" The commit is pushed to {GITHUB_URL}."
    assert asked.question == (
        "SpoolHQ commits the plan to main: 5 tickets, the spec and the shared settings. Everyone "
        "who can read the repository can read them. If it is public, that is everyone. If your CI "
        f"checks or formats every file, exclude .spoolhq/ there.{pushed}"
    )
    assert (asked.tickets, asked.now, asked.opened, asked.problem) == (5, "machine", False, None)
    assert ".spoolhq/tickets/T01-tagged.md" in asked.files and len(asked.files) == 9
    assert world.everything() == before
    world.move("repository")
    asked = preview("demo", "machine", projects_dir=world.projects_dir)
    assert asked.question == (
        "SpoolHQ removes .spoolhq/ from main. Your teammates no longer get the plan, and their "
        f"SpoolHQ asks them to keep a copy.{pushed}"
    )
    assert asked.tickets == 5 and json.dumps(asked.files).count("tickets/") == 5


@pytest.mark.parametrize(
    ("kind", "letter", "body"),
    [
        ("features", "F", "Text.  \n"),
        ("bugs", "B", "## What should have happened\n\nA.  \n\n## What happened\n\nB.\n"),
    ],
)
def test_briefs_move_with_the_plan_and_drafts_stay(
    world: World, kind: str, letter: str, body: str
) -> None:
    def brief(number: int, title: str) -> str:
        head = f"---\nid: {letter}0{number}\ntitle: {title}  # mine\ncreated: 2027-01-02\n---\n\n"
        return head + body

    folder = world.workspace / kind
    folder.mkdir()
    (folder / f"{letter}01-old.md").write_bytes(brief(1, "Old").replace("\n", "\r\n").encode())
    (folder / f"{letter}02-idea.md").write_bytes(brief(2, "Idea").encode())
    for name, number in (("T01-tagged.md", 1), ("T04-next.md", 1), ("T06-idea.md", 2)):
        path = world.workspace / "tickets" / name
        text = (
            path.read_bytes().decode().replace("phase: 2", f"feature: {letter}0{number}\nphase: 2")
        )
        path.write_bytes(text.replace("\r\n", "\n").encode())

    def briefs() -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in folder.iterdir()}

    def states() -> dict[str, str]:
        found = list_features("demo", projects_dir=world.projects_dir)
        assert found.invalid == []
        return {feature.brief.id: feature.state for feature in found.features}

    before, plan, was = briefs(), world.plan(), states()
    assert was == {f"{letter}01": "open", f"{letter}02": "draft"}
    world.move("repository")
    assert set(briefs()) == {f"{letter}02-idea.md"}  # nobody approved it
    assert world.committed()[f"{kind}/{letter}01-old.md"] == before[f"{letter}01-old.md"]
    assert states() == was
    world.move("machine")
    assert (briefs(), world.plan(), states()) == (before, plan, was)
    assert world.committed() == {}

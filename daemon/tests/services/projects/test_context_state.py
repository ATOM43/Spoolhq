"""What ``CONTEXT.md`` is worth, whether a draft from the code is offered, and Confirm, with
the plan on the machine, in the repository, and with a bare repository standing in for GitHub."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.projects import (
    Claim,
    ContextStatus,
    Drafted,
    FeatureText,
    ProjectError,
    check_describable,
    check_plannable,
    confirm_context,
    context_state,
    context_status,
    has_spec,
    init_project,
    keep_description,
    load_project,
    open_plan,
    save_project,
    save_spec,
    spec_text,
)
from spoolhq.services.projects.agent_settings import RoleSettings
from spoolhq.services.projects.context_state import DESCRIBED, text_now
from spoolhq.services.projects.description import DESCRIBE_FILE
from spoolhq.services.projects.model import TemplateInfo
from tests.conftest import (
    GITHUB_URL,
    commit_file,
    make_github_remote,
    push_elsewhere,
    run_git,
    set_identity,
    write_hook,
)
from tests.repo_plan import commit_plan, local_settings, make_repo_project, snapshot, write_local

TEXT = "# demo\n\nA library app.\n"
CLAIM = Claim(claim="Fines by card", source="README.md", why="No code")
SHORT = FeatureText(name="Lend", what="A member borrows. In full.")
LEFT = FeatureText(name="Fines", what="A late book costs 1 euro.")


class World:
    def __init__(self, repo: Path, workspace: Path, bare: Path | None = None) -> None:
        self.repo, self.workspace, self.bare = repo, workspace, bare
        self.projects_dir = workspace.parent

    def draft(
        self,
        text: str = TEXT,
        *lists: tuple[FeatureText, ...],
    ) -> bool:
        before = text_now(open_plan("demo", projects_dir=self.projects_dir))
        drafted = Drafted(text, run_git(self.repo, "rev-parse", "HEAD").strip(), (CLAIM,), *lists)
        return keep_description("demo", drafted, before, projects_dir=self.projects_dir)

    def status(self) -> ContextStatus:
        return context_status("demo", projects_dir=self.projects_dir)

    def confirm(self) -> None:
        confirm_context("demo", projects_dir=self.projects_dir)

    def save(self, text: str) -> None:
        save_spec("demo", text, projects_dir=self.projects_dir)

    def text(self) -> str | None:
        return spec_text("demo", projects_dir=self.projects_dir)

    def refused(self, replace: bool = False) -> str | None:
        settings = load_project("demo", projects_dir=self.projects_dir)
        try:
            check_describable(settings, projects_dir=self.projects_dir, replace=replace)
        except ProjectError as exc:
            return str(exc)
        return None

    def log(self) -> list[str]:
        found = run_git(self.repo, "log", "--format=%s", "main").splitlines()
        if self.bare is not None:
            assert run_git(self.bare, "log", "--format=%s", "main").splitlines() == found
        return found

    def state(self) -> object:
        git = [
            run_git(self.repo, *args)
            for args in (
                ("for-each-ref", "refs/heads"),
                ("ls-files", "-s"),
                ("status", "--porcelain"),
            )
        ]
        there = run_git(self.bare, "for-each-ref") if self.bare is not None else ""
        config = (self.repo / ".git" / "config").read_bytes()
        return snapshot(self.workspace, self.repo), git, there, config


Make = Callable[[str], World]


@pytest.fixture
def make(git_repo: Path, projects_dir: Path, tmp_path: Path) -> Make:
    """``demo``, with code and no spec. ``machine``, ``local`` or ``github``."""

    def build(place: str) -> World:
        set_identity(git_repo)
        commit_file(git_repo, "app.py", "x = 1\n", "code")
        if place == "machine":
            return World(git_repo, init_project("demo", git_repo, projects_dir=projects_dir).path)
        workspace = make_repo_project(git_repo, projects_dir, {"project.yaml": ""})
        if place == "local":
            return World(git_repo, workspace)
        bare = make_github_remote(git_repo, tmp_path / "remote.git")
        write_local(workspace, local_settings(git_repo, git={"remote": GITHUB_URL}))
        return World(git_repo, workspace, bare)

    return build


PLACES = pytest.mark.parametrize("place", ["machine", "local", "github"])
IN_REPO = pytest.mark.parametrize("place", ["local", "github"])


@PLACES
def test_a_draft_reaches_agents_only_after_confirm(make: Make, place: str) -> None:
    world = make(place)
    assert (world.status().state, world.status().offered) == ("missing", True)
    commits = world.log()
    assert world.draft()
    status = world.status()
    assert (status.state, status.offered, status.described, status.edited) == (
        "unconfirmed",
        True,
        True,
        False,
    )
    assert status.unconfirmed == (CLAIM,)
    assert status.commits_to == (None if place == "machine" else "main")
    assert status.pushes == (place == "github")
    assert world.text() is None and not has_spec("demo", projects_dir=world.projects_dir)
    assert world.log() == commits  # nothing in the repository yet

    world.confirm()
    status = world.status()
    assert (status.state, status.offered, status.described) == ("confirmed", False, True)
    assert (status.unconfirmed, status.commits_to) == ((), None)
    assert world.text() == TEXT
    if place == "machine":
        assert world.log() == commits
    else:
        assert world.log() == ["docs: describe the project", *commits]
        changed = run_git(world.repo, "diff", "--name-only", "main^", "main")
        assert changed == ".spoolhq/CONTEXT.md\n"
        assert not (world.workspace / "CONTEXT.md").exists()
    assert run_git(world.repo, "status", "--porcelain") == ""
    after = world.state()
    world.confirm()  # once more changes nothing
    assert world.state() == after


@PLACES
def test_no_plan_is_made_from_a_description(make: Make, place: str) -> None:
    world = make(place)
    check_plannable("demo", projects_dir=world.projects_dir)
    world.draft()
    for _ in range(2):
        with pytest.raises(ProjectError, match="says what the project does today"):
            check_plannable("demo", projects_dir=world.projects_dir)
        world.confirm()
    assert DESCRIBED == (
        "This text says what the project does today. Add a feature for something new"
    )


@pytest.mark.parametrize(
    ("place", "why"),
    [("local", "dirty"), ("github", "dirty"), ("github", "protected")],
)
def test_a_failed_commit_marks_nothing(make: Make, place: str, why: str) -> None:
    world = make(place)
    world.draft()
    if why == "dirty":
        (world.repo / "mine.txt").write_text("x", encoding="utf-8")
    else:
        assert world.bare is not None
        write_hook(world.bare, "pre-receive", 'echo "error: GH006: Protected branch" >&2\nexit 1')
    before = world.state()
    with pytest.raises(ProjectError, match="uncommitted changes|main is protected"):
        world.confirm()
    assert world.state() == before
    assert world.status().state == "unconfirmed" and world.text() is None


def test_confirm_with_the_checkout_behind_its_remote(make: Make, tmp_path: Path) -> None:
    world = make("github")
    world.draft()
    assert world.bare is not None
    push_elsewhere(world.bare, tmp_path / "mate", "other.py", "a teammate's")
    world.confirm()
    assert world.log()[:2] == ["docs: describe the project", "a teammate's"]
    assert world.text() == TEXT


@PLACES
def test_an_edited_draft_is_confirmed_as_it_is_now(make: Make, place: str) -> None:
    world = make(place)
    world.draft()
    world.save("# demo\n\nMine.\n")
    status = world.status()
    assert (status.state, status.edited, status.unconfirmed) == ("unconfirmed", True, (CLAIM,))
    assert world.refused() is not None and world.refused(replace=True) is None
    world.confirm()
    assert world.text() == "# demo\n\nMine.\n"
    assert "confirmed already" in (world.refused(replace=True) or "")


@PLACES
def test_emptying_the_text_removes_the_mark(make: Make, place: str) -> None:
    world = make(place)
    world.draft()
    world.save("  \n")
    assert not (world.workspace / DESCRIBE_FILE).exists()
    status = world.status()
    assert (status.state, status.described, status.offered) == ("missing", False, True)
    with pytest.raises(ProjectError, match="nothing to confirm"):
        world.confirm()
    world.save("# My own\n")
    assert not world.status().described and world.text() == "# My own\n"
    check_plannable("demo", projects_dir=world.projects_dir)


@PLACES
def test_what_was_shortened_waits_with_the_draft(make: Make, place: str) -> None:
    world = make(place)

    def lists() -> tuple[object, object]:
        status = world.status()  # read from the disk each time, as after a restart
        return status.shortened, status.left_out

    assert lists() == ((), ())
    world.draft(TEXT, (SHORT,), (LEFT,))
    assert lists() == ((SHORT,), (LEFT,))
    world.save("# demo\n\nMine.\n")
    assert lists() == ((SHORT,), (LEFT,))
    world.draft(TEXT, (LEFT,))
    assert lists() == ((LEFT,), ())
    world.draft(TEXT)
    assert lists() == ((), ())

    world.draft(TEXT, (SHORT,), (LEFT,))
    world.save("")
    assert lists() == ((), ())
    world.draft(TEXT, (SHORT,), (LEFT,))
    world.confirm()
    assert lists() == ((), ())
    mark = json.loads((world.workspace / DESCRIBE_FILE).read_text(encoding="utf-8"))
    assert (mark["shortened"], mark["left_out"]) == ([], [])


def test_a_mark_from_before_it_had_the_lists(make: Make) -> None:
    world = make("machine")
    world.draft()
    path = world.workspace / DESCRIBE_FILE
    mark = json.loads(path.read_text(encoding="utf-8"))
    del mark["shortened"], mark["left_out"]
    path.write_text(json.dumps(mark), encoding="utf-8")
    assert world.status().unconfirmed == (CLAIM,) and world.status().shortened == ()


def test_what_a_draft_would_use(make: Make) -> None:
    world = make("machine")
    status = world.status()
    assert (status.planner_backend, status.planner_model) == ("claude-code-cli", None)
    settings = load_project("demo", projects_dir=world.projects_dir)
    settings.agents.planner = RoleSettings(backend="codex-cli", model="some-model", effort="high")
    save_project(settings, projects_dir=world.projects_dir)
    status = world.status()
    assert (status.planner_backend, status.planner_model) == ("codex-cli", "some-model")
    assert status.planner_effort == "high"


def test_ones_own_text(make: Make) -> None:
    machine = make("machine")
    machine.save("# My own\n")
    assert (machine.status().state, machine.status().offered) == ("confirmed", False)


@IN_REPO
def test_ones_own_text_with_the_plan_in_the_repository_is_confirmed_too(
    make: Make, place: str
) -> None:
    world = make(place)
    world.save("# My own\n")
    status = world.status()
    assert (status.state, status.offered, status.edited) == ("unconfirmed", True, True)
    assert world.text() == "# My own\n"  # as before T141: agents get it
    world.confirm()
    assert world.status().state == "confirmed" and world.log()[0] == "docs: describe the project"
    assert not world.status().described


def test_a_text_written_meanwhile_stays(make: Make) -> None:
    world = make("machine")
    before = text_now(open_plan("demo", projects_dir=world.projects_dir))
    world.save("# My own\n")
    drafted = Drafted(TEXT, "0" * 40, ())
    assert not keep_description("demo", drafted, before, projects_dir=world.projects_dir)
    assert world.text() == "# My own\n" and not (world.workspace / DESCRIBE_FILE).exists()


def test_a_text_that_cannot_be_written_leaves_the_old_mark(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = make("machine")
    world.draft()
    before = world.state()

    def full(*_: object) -> None:
        raise OSError("no space")

    monkeypatch.setattr("spoolhq.services.projects.plan.Plan.write_spec", full)
    with pytest.raises(OSError, match="no space"):
        world.draft("# Another\n")
    assert world.state() == before


def test_a_damaged_mark_keeps_the_text_from_agents(make: Make) -> None:
    world = make("machine")
    world.draft()
    (world.workspace / DESCRIBE_FILE).write_text("{", encoding="utf-8")
    assert world.status().state == "unconfirmed" and world.text() is None


def test_what_is_offered(make: Make, git_repo: Path) -> None:
    world = make("machine")
    assert world.status().offered and world.refused() is None
    settings = load_project("demo", projects_dir=world.projects_dir)
    settings.template = TemplateInfo(name="web", source="web")
    save_project(settings, projects_dir=world.projects_dir)
    assert not world.status().offered and "template" in (world.refused() or "")


def test_an_empty_repository_has_nothing_to_describe(git_repo: Path, projects_dir: Path) -> None:
    ui = {"docs/ui/spec.md": "x", ".spoolhq/project.yaml": ""}
    set_identity(git_repo)
    world = World(git_repo, init_project("demo", git_repo, projects_dir=projects_dir).path)
    assert "no code" in (world.refused() or "")
    for name, text in ui.items():
        (git_repo / name).parent.mkdir(parents=True, exist_ok=True)
        commit_file(git_repo, name, text, "plan")
    assert not world.status().offered
    world.save("# A new project\n")
    assert context_state("demo", projects_dir=projects_dir) == "confirmed"


def test_a_teammates_project(make: Make) -> None:
    world = make("local")
    assert world.status().offered
    commit_plan(world.repo, {"CONTEXT.md": "# Theirs\n"})
    status = world.status()
    assert (status.state, status.offered, status.described) == ("confirmed", False, False)


def test_a_stop_between_the_commit_and_the_mark_counts_as_confirmed(make: Make) -> None:
    world = make("local")
    world.draft()
    mark = (world.workspace / DESCRIBE_FILE).read_bytes()
    draft = (world.workspace / "CONTEXT.md").read_bytes()
    world.confirm()
    (world.workspace / DESCRIBE_FILE).write_bytes(mark)
    (world.workspace / "CONTEXT.md").write_bytes(draft)
    assert (world.status().state, world.status().described) == ("confirmed", True)
    world.confirm()
    assert json.loads((world.workspace / DESCRIBE_FILE).read_text("utf-8"))["confirmed"] is True
    assert not (world.workspace / "CONTEXT.md").exists()


def test_confirm_keeps_the_uncommitted_spec_of_a_new_project(
    git_repo: Path, projects_dir: Path
) -> None:
    """Its spec is approved with the first plan, so there is nothing to confirm yet."""
    world = World(git_repo, make_repo_project(git_repo, projects_dir, {"project.yaml": ""}))
    world.save("# A new project\n")
    assert world.status().state == "confirmed"
    before = world.state()
    world.confirm()
    assert world.state() == before and world.text() == "# A new project\n"

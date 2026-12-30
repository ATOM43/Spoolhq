"""What SpoolHQ commits for the plan reaches GitHub, so the tickets after it are delivered
(T156). A local bare repository stands in for GitHub; agents and gates are fakes."""

import base64
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.git import direct, own
from spoolhq.services.planner import PlannerError, approve_plan, ui_commit
from spoolhq.services.planner.ui_images import ImageAbout, UiImageError, add_ui_image
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import Delivery, acceptance
from spoolhq.services.runs import RunRegistry, RunStatus
from spoolhq.services.stack import StackError, apply, apply_stack
from spoolhq.services.stack.choice import Choice, PlannedStack, planned_stack
from spoolhq.services.tickets import load_ticket
from tests.conftest import (
    GITHUB_URL,
    PNG,
    REFERENCES,
    UI_SPEC,
    commit_file,
    make_github_remote,
    push_elsewhere,
    run_git,
    write_hook,
)
from tests.services.runloop.conftest import LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_acceptance_approval import drafts
from tests.services.runloop.test_acceptance_run import (
    CASES,
    GOOD,
    author,
    generated,
    test_command,  # noqa: F401 - command cases may run it
)
from tests.services.runloop.test_notes_files import outcome, run

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

GH006 = 'echo "error: GH006: Protected branch update failed" >&2\nexit 1'


def git(repo: Path, *args: str) -> str:
    return run_git(repo, *args).strip()


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "main")


def subjects(repo: Path) -> list[str]:
    """On ``main`` since the first commit, newest first."""
    return git(repo, "log", "--format=%s", "main").splitlines()[:-1]


def state(repo: Path) -> tuple[str, str, str]:
    return head(repo), run_git(repo, "status", "--porcelain", "-uall"), git(repo, "ls-files", "-s")


@pytest.fixture
def bare(repo: Path, project: Path, projects_dir: Path, tmp_path: Path) -> Path:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.git.remote = GITHUB_URL
    save_project(settings, projects_dir=projects_dir)
    return make_github_remote(repo, tmp_path / "remote.git")


@pytest.fixture
def delivered(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    clock: ManualClock,
    registry: RunRegistry,
    repo: Path,
    bare: Path,
) -> Callable[..., None]:
    """Runs T01 with a real delivery, the answers of ``first`` before the implementer's."""

    def check(*first: Path) -> None:
        loop, _ = make_loop(
            [*first, transcripts.implement()],
            [transcripts.review("approve")],
            integrator=Delivery(clock=clock),
        )
        run(loop)
        status, reason, _ = outcome(registry)
        assert status is RunStatus.DONE, reason
        assert head(repo) == head(bare) and subjects(bare)[0] == "T01: Say hello T01"
        assert git(repo, "status", "--porcelain") == ""

    return check


# --- acceptance cases -------------------------------------------------------------------


def test_a_ticket_that_writes_its_cases_first_is_delivered(
    delivered: Callable[..., None], transcripts: Transcripts, project: Path, bare: Path
) -> None:
    generated(project)
    delivered(author(transcripts, GOOD))
    assert subjects(bare) == ["T01: Say hello T01", "spool: T01 acceptance cases"]


@pytest.mark.parametrize("problem", ["protected", "ahead", "offline"])
def test_cases_that_cant_be_pushed_block_the_ticket(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    project: Path,
    bare: Path,
    projects_dir: Path,
    problem: str,
) -> None:
    generated(project)
    expected = "main is protected on GitHub, and SpoolHQ has to commit T01's acceptance cases there"
    if problem == "protected":
        write_hook(bare, "pre-receive", GH006)
    elif problem == "ahead":
        mine = commit_file(repo, "mine.txt", "x\n", "my own work")
        expected = f"push or reset them first:\n  {mine[:7]} my own work"
    else:
        git(repo, "config", f"url.{(bare.parent / 'gone').as_posix()}.insteadOf", GITHUB_URL)
        git(repo, "config", "--unset", f"url.{bare.as_posix()}.insteadOf")
        expected = f"cannot fetch main from {GITHUB_URL}: git fetch failed"
    before, there = state(repo), head(bare)
    loop, _ = make_loop([author(transcripts, GOOD)])
    run(loop)
    status, reason, attempts = outcome(registry)
    assert status is RunStatus.BLOCKED and attempts == []
    assert (reason or "").startswith("cannot commit T01's acceptance cases: ")
    assert expected in (reason or "")
    assert load_ticket("demo", "T01", projects_dir=projects_dir).meta.status == "blocked"
    assert state(repo) == before and head(bare) == there
    # Only a push that is refused needs the cases first; the rest is known before any agent.
    assert len(loop.agents.implementer.calls) == (problem == "protected")  # type: ignore[union-attr]


def test_cases_pushed_before_a_crash_are_used_and_not_written_again(
    delivered: Callable[..., None],
    transcripts: Transcripts,
    repo: Path,
    project: Path,
    bare: Path,
    projects_dir: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from spoolhq.services.agents import FakeRunner

    generated(project)
    settings = load_project("demo", projects_dir=projects_dir)
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    before = head(repo)

    def crash(*_args: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(direct, "_follow", crash)
        runner = FakeRunner([author(transcripts, GOOD)])
        with pytest.raises(KeyboardInterrupt):
            acceptance.ensure_cases(settings, project, ticket, runner, home)
    assert head(repo) == before != head(bare)
    delivered()  # no answer for an authoring pass
    assert subjects(bare) == ["T01: Say hello T01", "spool: T01 acceptance cases"]


def test_main_moving_while_a_ticket_starts_doesnt_block_it(
    delivered: Callable[..., None],
    transcripts: Transcripts,
    project: Path,
    bare: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As when approval's pass lands another ticket's cases between the fetch and the move."""
    generated(project)
    push_elsewhere(bare, bare.parent / "mate", "theirs.txt", "theirs")
    real, moves = own.advance, [1]

    def moved_once(*args: object, **kwargs: object) -> bool:
        return not moves.pop() if moves else real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(own, "advance", moved_once)
    delivered(author(transcripts, GOOD))
    assert moves == [] and subjects(bare)[1:] == ["spool: T01 acceptance cases", "theirs"]


def test_a_file_that_arrives_while_the_cases_are_written_is_kept(
    transcripts: Transcripts,
    repo: Path,
    project: Path,
    bare: Path,
    projects_dir: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from spoolhq.services.agents import FakeRunner

    generated(project)
    settings = load_project("demo", projects_dir=projects_dir)
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    real = acceptance.author_cases

    def slow(*args: object, **kwargs: object) -> object:
        push_elsewhere(bare, bare.parent / "mate", CASES, "theirs")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(acceptance, "author_cases", slow)
    runner = FakeRunner([author(transcripts, GOOD)])
    ensured = acceptance.ensure_cases(settings, project, ticket, runner, home)
    assert (ensured.committed, ensured.error) == (None, None)
    assert subjects(bare) == subjects(repo) == ["theirs"]
    assert git(repo, "show", f"main:{CASES}") == "theirs"


def test_an_approval_writes_no_cases_that_couldnt_be_committed(
    transcripts: Transcripts,
    repo: Path,
    project: Path,
    bare: Path,
    projects_dir: Path,
    home: Path,
) -> None:
    import threading

    from spoolhq.services.agents import FakeRunner

    generated(project)
    commit_file(repo, "mine.txt", "x\n", "my own work")
    lines: list[str] = []
    runner = FakeRunner([author(transcripts, GOOD)])
    done = acceptance.author_plan(
        load_project("demo", projects_dir=projects_dir),
        project,
        [load_ticket("demo", "T01", projects_dir=projects_dir)],
        runner,
        home,
        cancel=threading.Event(),
        report=lines.append,
    )
    assert (done.written, done.failed, runner.calls) == (0, 1, [])
    assert "my own work" in lines[0] and head(bare) != head(repo)


# --- the UI spec and images -------------------------------------------------------------


@pytest.fixture
def ui_plan(project: Path, repo: Path) -> None:
    """The tickets as drafts of a plan with a UI spec, and a new screenshot."""
    drafts(project)
    plan = project / ".spoolhq" / "plan.json"
    plan.parent.mkdir(exist_ok=True)
    plan.write_text(json.dumps({"tickets": {}, "ui_spec": {"done": []}}), encoding="utf-8")
    (project / "UI.md").write_text(UI_SPEC, encoding="utf-8", newline="\n")
    image = repo / REFERENCES / "new.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(PNG)


@pytest.mark.usefixtures("ui_plan")
@pytest.mark.parametrize("behind", [False, True])
def test_a_ticket_after_an_approval_with_a_ui_is_delivered(
    delivered: Callable[..., None], bare: Path, projects_dir: Path, behind: bool
) -> None:
    if behind:  # the untracked screenshot doesn't stop main from catching up
        push_elsewhere(bare, bare.parent / "mate", "theirs.txt", "theirs")
    approve_plan("demo", projects_dir=projects_dir)
    plan = ["docs: UI spec for the approved plan", "docs: add UI reference images"]
    assert subjects(bare) == plan + ["theirs"] * behind
    delivered()


@pytest.mark.usefixtures("ui_plan")
def test_images_that_cant_be_pushed_are_untracked_again(
    delivered: Callable[..., None], repo: Path, bare: Path, projects_dir: Path
) -> None:
    before, there = state(repo), head(bare)
    write_hook(bare, "pre-receive", GH006)
    message = "SpoolHQ has to commit the UI reference images there.*GitHub remote. Nothing changed$"
    with pytest.raises(PlannerError, match=message):
        approve_plan("demo", projects_dir=projects_dir)
    assert state(repo) == before and head(bare) == there
    assert load_ticket("demo", "T01", projects_dir=projects_dir).meta.status == "draft"
    (bare / "hooks" / "pre-receive").unlink()
    approve_plan("demo", projects_dir=projects_dir)
    delivered()


@pytest.mark.usefixtures("ui_plan")
def test_images_on_a_remote_that_moves_are_tried_again(
    repo: Path, bare: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, moves = ui_commit.commit_paths, [1]

    def moving(*args: object) -> str:
        if moves:
            push_elsewhere(bare, bare.parent / "mate", f"theirs{moves.pop()}.txt", "theirs")
        return real(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(ui_commit, "commit_paths", moving)
    approve_plan("demo", projects_dir=projects_dir)
    assert head(repo) == head(bare)
    assert subjects(bare)[1:] == ["docs: add UI reference images", "theirs"]


@pytest.mark.usefixtures("ui_plan")
def test_an_image_commit_that_cant_be_taken_back_is_named(
    repo: Path, bare: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_hook(bare, "pre-receive", "exit 1")

    def stuck(*_args: object) -> None:
        raise ui_commit.GitError("ref locked")

    monkeypatch.setattr(ui_commit, "take_back", stuck)
    with pytest.raises(PlannerError, match=r"main still has the commit \w{7}: ref locked$"):
        approve_plan("demo", projects_dir=projects_dir)


def test_a_ticket_after_an_image_from_the_spec_tab_is_delivered(
    delivered: Callable[..., None], repo: Path, project: Path, bare: Path, projects_dir: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    content = base64.b64encode(PNG).decode("ascii")
    add_ui_image(settings, project, "a.png", content, ImageAbout())
    assert subjects(bare) == ["docs: add UI reference a.png"]
    before = state(repo)
    write_hook(bare, "pre-receive", GH006)
    with pytest.raises(UiImageError, match="has to commit the reference image b.png there"):
        add_ui_image(settings, project, "b.png", content, ImageAbout())
    assert state(repo) == before
    (bare / "hooks" / "pre-receive").unlink()
    delivered()


# --- a chosen template ------------------------------------------------------------------


@pytest.fixture
def stack(project: Path, bare: Path, projects_dir: Path, builtin_fixture: str) -> PlannedStack:
    choice = Choice(template=builtin_fixture, version="1", reason="It fits", inputs="x")
    return planned_stack(load_project("demo", projects_dir=projects_dir), choice)


def test_a_ticket_after_a_chosen_template_is_delivered(
    delivered: Callable[..., None], stack: PlannedStack, bare: Path, projects_dir: Path
) -> None:
    push_elsewhere(bare, bare.parent / "mate", "theirs.txt", "theirs")
    with apply_stack(stack, projects_dir=projects_dir):
        assert subjects(bare)[0].startswith("chore: generate from fixture")  # before the tickets
    delivered()


def test_a_template_that_cant_be_pushed_changes_nothing(
    stack: PlannedStack, repo: Path, project: Path, bare: Path, projects_dir: Path
) -> None:
    write_hook(bare, "pre-receive", GH006)
    before, there = state(repo), head(bare)
    settings = (project / "project.yaml").read_bytes()
    message = "nothing changed: main is protected on GitHub, .* commit the template's files there"
    with (
        pytest.raises(StackError, match=message),
        apply_stack(stack, projects_dir=projects_dir),
    ):
        raise AssertionError("the tickets must wait for the push")
    assert state(repo) == before and head(bare) == there
    assert (project / "project.yaml").read_bytes() == settings


@pytest.mark.parametrize("times", [1, 3])
def test_a_template_on_a_remote_that_moves(
    stack: PlannedStack,
    repo: Path,
    bare: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    times: int,
) -> None:
    real, moved = apply.commit_paths, [0]

    def moving(*args: object) -> str:
        if moved[0] < times:
            moved[0] += 1
            push_elsewhere(bare, bare.parent / "mate", f"theirs{moved[0]}.txt", "theirs")
        return real(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(apply, "commit_paths", moving)
    if times == 3:
        with (
            pytest.raises(StackError, match="nothing changed: main moved 3 times"),
            apply_stack(stack, projects_dir=projects_dir),
        ):
            pass
        assert subjects(bare) == ["theirs"] * 3 and git(repo, "status", "--porcelain") == ""
    else:
        with apply_stack(stack, projects_dir=projects_dir):
            pass
        assert head(repo) == head(bare) and len(subjects(bare)) == 2


def test_a_failure_after_the_templates_push_says_what_stays_on_github(
    delivered: Callable[..., None], stack: PlannedStack, repo: Path, bare: Path, projects_dir: Path
) -> None:
    before = state(repo)
    with (
        pytest.raises(StackError, match="couldn't put back main on GitHub: disk full"),
        apply_stack(stack, projects_dir=projects_dir),
    ):
        raise OSError("disk full")
    assert state(repo) == before
    with apply_stack(stack, projects_dir=projects_dir):  # catches up, no second commit
        pass
    assert len(subjects(bare)) == 1
    delivered()

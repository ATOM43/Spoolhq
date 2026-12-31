"""A stop after every step of a move: the project loads, nothing runs, and the same move again
finishes it."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.moving import MoveRefused, back, finish_open_moves, into, preview
from spoolhq.services.projects import load_project, plan_in, settings_to_run
from spoolhq.services.projects.open_move import MoveOpen, Place
from spoolhq.services.runs import RunLog
from tests.conftest import push_elsewhere
from tests.repo_plan import SPEC, commit_plan
from tests.services.moving.conftest import BACK, GITHUB, INTO, LOCAL, STATUSES, World, ticket, write

pytestmark = pytest.mark.integration


class Stopped(BaseException):
    """The power went out: nothing cleans up."""


STEPS: dict[Place, list[tuple[Any, str]]] = {
    "repository": [
        (into, "copy_aside"),
        (into.proof, "set_tags"),
        (into, "write_states"),
        (into, "change_plan"),
        (into, "confirm_own_change"),
        (into, "keep_copy"),
        (into, "_switch"),
        (into, "drop_copies"),
    ],
    "machine": [
        (back, "copy_aside"),
        (back, "place_files"),
        (back, "write_atomic"),
        (back, "change_plan"),
        (back, "keep_copy"),
    ],
}
ALL = [
    pytest.param(to, owner, name, first, id=f"{to}-{'before' if first else 'after'}-{name}")
    for to, steps in STEPS.items()
    for owner, name in steps
    for first in ((True, False) if (owner, name) == steps[0] else (False,))
]


def stop(patch: pytest.MonkeyPatch, owner: Any, name: str, first: bool = False) -> None:
    real: Callable[..., Any] = getattr(owner, name)

    def step(*args: Any, **more: Any) -> Any:
        if not first:
            real(*args, **more)
        raise Stopped

    patch.setattr(owner, name, step)


def stopped(world: World, to: Place, owner: Any, name: str, first: bool = False) -> None:
    with pytest.MonkeyPatch.context() as patch, pytest.raises(Stopped):
        stop(patch, owner, name, first)
        world.move(to)


@pytest.mark.parametrize(("to", "owner", "name", "first"), ALL)
def test_moving_again_finishes_it(
    world: World, to: Place, owner: Any, name: str, first: bool
) -> None:
    before = world.plan()
    if to == "machine":
        world.move("repository")
    stopped(world, to, owner, name, first)

    assert load_project("demo", projects_dir=world.projects_dir).name == "demo"
    assert world.statuses() == STATUSES  # each ticket once, and none became a draft
    with pytest.raises(MoveOpen, match=f"move-plan demo --to {to}"):
        settings_to_run("demo", projects_dir=world.projects_dir)
    asked = preview("demo", to, projects_dir=world.projects_dir)
    assert asked.opened and asked.problem is None and asked.question
    other: Place = "machine" if to == "repository" else "repository"
    with pytest.raises(MoveRefused, match=f"Finish it first: .* --to {to}"):
        world.move(other)

    world.move(to)
    assert world.statuses() == STATUSES
    assert world.subjects() == ([INTO] if to == "repository" else [BACK, INTO])
    assert not (world.workspace / ".spoolhq/move.json").exists()
    assert not (world.workspace / ".spoolhq/before-move.new").exists()
    settings_to_run("demo", projects_dir=world.projects_dir)
    if to == "repository":
        world.move("machine")
    assert world.plan() == before


@LOCAL
def test_the_daemons_start_finishes_it(world: World, caplog: pytest.LogCaptureFixture) -> None:
    stopped(world, "repository", into, "change_plan")
    with RunLog(world.workspace, daemon_instance="next") as log:
        (world.repo / "mine.txt").write_text("x", encoding="utf-8")
        finish_open_moves(world.projects_dir, lambda _: log)
        assert "cannot finish moving the plan" in caplog.text
        with pytest.raises(MoveOpen):
            settings_to_run("demo", projects_dir=world.projects_dir)
        (world.repo / "mine.txt").unlink()
        finish_open_moves(world.projects_dir, lambda _: log)
    settings_to_run("demo", projects_dir=world.projects_dir)
    assert world.subjects() == [INTO] and plan_in(world.workspace).in_repository


# Changes behind the commit --------------------------------------------------------------


def edit(path: Path, text: bytes = b"\nAnd wave.\n") -> None:
    path.write_bytes(path.read_bytes() + text)


def test_the_users_own_edit_is_committed_on_top(world: World) -> None:
    stopped(world, "repository", into, "change_plan")
    edit(world.workspace / "tickets/T05-stuck.md")
    write(world.workspace / "tickets/T07-new.md", ticket("T07", "ready"))
    (world.workspace / "TEMPLATE.md").unlink()
    world.move("repository")
    assert world.subjects() == ["docs: edit SpoolHQ's plan", INTO]
    assert world.committed()["tickets/T05-stuck.md"].endswith(b"\nAnd wave.\n")
    assert "TEMPLATE.md" not in world.committed()
    assert set(world.plan()) >= {"project.yaml", "tickets/T06-idea.md"}
    assert not (world.workspace / "tickets/T05-stuck.md").exists()
    assert world.statuses().items() >= STATUSES.items()


@LOCAL
@pytest.mark.parametrize("both", [False, True])
def test_someone_elses_edit_stops_it_and_is_named(world: World, both: bool) -> None:
    stopped(world, "repository", into, "change_plan")
    theirs = world.committed()["tickets/T05-stuck.md"] + b"\nTheirs.\n"
    commit_plan(world.repo, {"tickets/T05-stuck.md": theirs})
    if both:
        edit(world.workspace / "tickets/T05-stuck.md")
    before = world.everything()
    message = r"\.spoolhq/tickets/T05-stuck\.md was changed in the repository by someone else"
    with pytest.raises(MoveRefused, match=message):
        world.move("repository")
    assert world.everything() == before
    if not both:  # the same change here is one of the two ways on
        edit(world.workspace / "tickets/T05-stuck.md", b"\nTheirs.\n")
        world.move("repository")
        assert world.committed()["tickets/T05-stuck.md"] == theirs


@GITHUB
def test_someone_elses_edit_during_the_way_back(world: World, tmp_path: Path) -> None:
    world.move("repository")
    stopped(world, "machine", back, "write_atomic")
    assert world.bare is not None
    push_elsewhere(world.bare, tmp_path / "mate", ".spoolhq/CONTEXT.md", "Theirs.")
    with pytest.raises(MoveRefused, match=r"\.spoolhq/CONTEXT\.md was changed .* someone else"):
        world.move("machine")
    # The plan is on this machine, and the user's edits there stay.
    edit(world.workspace / "tickets/T05-stuck.md")
    push_elsewhere(world.bare, tmp_path / "mate", ".spoolhq/CONTEXT.md", SPEC.rstrip())
    world.move("machine")
    assert world.committed() == {}
    assert world.plan()["tickets/T05-stuck.md"].endswith(b"\nAnd wave.\n")

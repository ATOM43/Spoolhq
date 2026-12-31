"""Every reason not to move a plan: the message says what to do, and nothing changed."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.moving import MoveRefused, files, into, preview
from spoolhq.services.projects import committed
from spoolhq.services.projects.open_move import Place
from tests.conftest import push_elsewhere, run_git, write_hook
from tests.repo_plan import LINK, commit_plan, commit_special
from tests.services.moving.conftest import GITHUB, LOCAL, World, ticket, write

pytestmark = pytest.mark.integration
Break = Callable[[World], object]


def status(name: str) -> Break:
    return lambda w: write(w.workspace / "tickets/T05-stuck.md", ticket("T05", name))


def foreign(name: str) -> Break:
    def commit(world: World) -> None:
        (world.repo / name).parent.mkdir()
        (world.repo / name).write_text("x\n", encoding="utf-8", newline="\n")
        run_git(world.repo, "add", "--all")
        run_git(world.repo, "commit", "--quiet", "-m", "theirs")

    return commit


def merging(world: World) -> None:
    head = world.git("rev-parse", "HEAD")
    (world.repo / ".git/MERGE_HEAD").write_text(f"{head}\n", encoding="utf-8", newline="\n")


INTO: dict[str, tuple[Break, str]] = {
    "running": (status("running"), "T05 is running. Finish or discard it"),
    "awaiting": (status("awaiting_approval"), "T05 waits for approval. Finish or discard it"),
    "ticket": (lambda w: write(w.workspace / "tickets/T05-stuck.md", "x"), "tickets/T05-stuck.md"),
    "settings": (lambda w: write(w.workspace / "project.yaml", "name: [\n"), "project.yaml"),
    "state": (
        lambda w: write(w.workspace / ".spoolhq/ticket-state.json", "{"),
        "ticket-state.json is damaged",
    ),
    "dirty": (lambda w: write(w.repo / "mine.txt", "x"), "uncommitted changes"),
    "merge": (merging, "merge"),
    "folder": (foreign(".spoolhq/other.md"), "main already has .spoolhq/"),
    "spelling": (foreign(".SpoolHQ/other.md"), "main already has .SpoolHQ/"),
    "too big": (
        lambda w: write(w.workspace / "CONTEXT.md", "x" * (committed.MAX_BYTES + 1)),
        "CONTEXT.md",
    ),
    "not UTF-8": (lambda w: (w.workspace / "TEMPLATE.md").write_bytes(b"\xff"), "TEMPLATE.md"),
}


def refused(world: World, to: Place, message: str, asks: bool = True) -> None:
    before = world.everything()
    if asks:
        problem = preview("demo", to, projects_dir=world.projects_dir).problem
        assert problem is not None and message in problem
    with pytest.raises(MoveRefused) as caught:
        world.move(to)
    assert message in str(caught.value)
    assert world.everything() == before


@LOCAL
@pytest.mark.parametrize("case", INTO)
def test_into_the_repository(world: World, case: str) -> None:
    broken, message = INTO[case]
    write(world.workspace / ".spoolhq/before-move/old.md", "an earlier copy")
    broken(world)
    refused(world, "repository", message)


@LOCAL
def test_a_plan_is_where_it_is(world: World) -> None:
    refused(world, "machine", "is already on this machine")
    world.move("repository")
    refused(world, "repository", "is already in the repository")


def own_spec(world: World) -> None:
    write(world.workspace / "CONTEXT.md", "# My draft\n")


def damaged(world: World) -> None:
    commit_plan(world.repo, {"tickets/T05-stuck.md": b"\xff"})


BACK: dict[str, tuple[Break, str]] = {
    "spec": (own_spec, "Approve it or remove it, then move the plan"),
    "refused file": (damaged, "Repair it in the repository, then move the plan"),
    "template": (lambda w: commit_plan(w.repo, {"TEMPLATE.md": b"\xff"}), "TEMPLATE.md: not UTF-8"),
    "link": (
        lambda w: commit_special(w.repo, ".spoolhq/more/x", LINK, "../../x"),
        "is a link or a submodule",
    ),
    "dirty": (lambda w: write(w.repo / "mine.txt", "x"), "uncommitted changes"),
    "running": (
        lambda w: write(
            w.workspace / ".spoolhq/ticket-state.json",
            json.dumps({"tickets": {"T05": {"status": "running"}}}),
        ),
        "T05 is running",
    ),
}


@LOCAL
@pytest.mark.parametrize("case", BACK)
def test_back_to_the_machine(world: World, case: str) -> None:
    world.move("repository")
    broken, message = BACK[case]
    broken(world)
    world.git("reset", "--quiet")
    refused(world, "machine", message)


# The remote -----------------------------------------------------------------------------


@GITHUB
@pytest.mark.parametrize("to", ["repository", "machine"])
@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("echo 'GH006: Protected branch update failed' >&2; exit 1", "protected"),
        ("echo 'no space' >&2; exit 1", "no space"),
    ],
)
def test_a_refused_push(world: World, to: Place, script: str, message: str) -> None:
    if to == "machine":
        world.move("repository")
    assert world.bare is not None
    # What a move into the repository tags is true, so that may stay.
    world.git("tag", "--force", "ticket/T02", "main" if to == "repository" else "main^")
    write_hook(world.bare, "pre-receive", script)
    refused(world, to, message, asks=False)


@GITHUB
@pytest.mark.parametrize("to", ["repository", "machine"])
def test_a_remote_that_is_not_there(world: World, to: Place) -> None:
    if to == "machine":
        world.move("repository")
    assert world.bare is not None
    gone = world.bare.with_name("gone.git")
    world.bare.rename(gone)
    bare, world.bare = world.bare, None
    refused(world, to, "", asks=False)
    gone.rename(bare)
    world.move(to)


@GITHUB
def test_the_remote_got_a_plan_meanwhile(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert world.bare is not None
    bare = world.bare
    real = into.proof.set_tags

    def set_tags(*args: object) -> None:
        real(*args)  # type: ignore[arg-type]
        push_elsewhere(bare, tmp_path / "mate", ".spoolhq/CONTEXT.md", "Theirs.")

    monkeypatch.setattr(into.proof, "set_tags", set_tags)
    before = world.plan()
    with pytest.raises(MoveRefused, match="changed in the repository meanwhile"):
        world.move("repository")
    assert world.plan() == before
    assert not (world.workspace / ".spoolhq/move.json").exists()
    with pytest.raises(MoveRefused, match=r"main already has \.spoolhq/"):
        world.move("repository")


@pytest.mark.parametrize("name", ["CONTEXT.md", "tickets/T05-stuck.md", "project.yaml"])
@LOCAL
def test_no_link_is_followed(world: World, symlinks: None, name: str, tmp_path: Path) -> None:
    path = world.workspace / name
    outside = tmp_path / "outside"
    path.rename(outside)
    path.symlink_to(outside)
    refused(world, "repository", "is a link, and links are not followed")


@LOCAL
def test_a_disk_that_fails_halfway_leaves_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.move("repository")
    before, real = world.everything(), files.write_atomic

    def full(path: Path, text: str) -> None:
        if path.name == "T04-next.md":
            raise OSError(28, "No space left on device")
        real(path, text)

    monkeypatch.setattr(files, "write_atomic", full)
    with pytest.raises(MoveRefused, match="No space left"):
        world.move("machine")
    assert world.everything() == before


@pytest.mark.parametrize("name", ["T01-a:b.md", "T01-a\\b.md", "T01-a\nb.md", "T01-?.md"])
def test_a_ticket_name_that_is_no_file_name_everywhere(name: str) -> None:
    files.check_name("tickets/T01-fine.md")
    with pytest.raises(MoveRefused, match="Rename it in the repository"):
        files.check_name(f"tickets/{name}")

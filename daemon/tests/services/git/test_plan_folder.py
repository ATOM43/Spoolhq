"""A ticket's worktree without ``.spoolhq/`` on disk (T157): each git step on its own."""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.git import (
    GitError,
    PlanFolderError,
    Worktree,
    WorktreeManager,
    commit_files,
    commit_staged,
    conclude_merge,
    empty_plan_folder,
    hide_plan,
    hides_plan,
    merge_in,
    plan_folder,
    restore_branch,
    run_git,
    runner,
    sparse,
    start_squash,
    undo_merge,
    unstage,
)
from tests.conftest import run_git as git
from tests.conftest import write_git_file
from tests.repo_plan import commit_plan

PLAN = {"CONTEXT.md": "Greet.\n", "tickets/T01-x.md": "one\n", "tickets/T02-x.md": "two\n"}


@pytest.fixture
def repo(wt_repo: Path) -> Path:
    commit_plan(wt_repo, PLAN)
    return wt_repo


@pytest.fixture
def wt(repo: Path, manager: WorktreeManager) -> Worktree:
    return manager.create("T01", "Say hi", 1)


def write(tree: Path, name: str, text: str = "x\n") -> None:
    path = tree / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def plan(tree: Path, ref: str = "HEAD") -> str:
    return git(tree, "rev-parse", f"{ref}:.spoolhq").strip()


def assert_hidden(tree: Path, like: str = "main") -> None:
    """Nothing on disk, clean for the agent's own git, and the plan complete in the commit."""
    assert not os.path.lexists(tree / ".spoolhq")
    assert git(tree, "status", "--porcelain") == ""
    assert plan(tree) == plan(tree, like)


# --- creating -----------------------------------------------------------------------------


def test_a_new_worktree_has_everything_but_the_plan(repo: Path, wt: Worktree) -> None:
    assert_hidden(wt.path)
    assert (wt.path / "README.md").read_text("utf-8") == "# demo\n"
    assert hides_plan(wt.path) and not hides_plan(repo) and not wt.plan_stays
    assert (repo / ".spoolhq" / "CONTEXT.md").is_file()
    assert git(repo, "status", "--porcelain") == ""


def test_what_fails_while_the_plan_is_hidden_is_undone(
    repo: Path, manager: WorktreeManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_: Path) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("spoolhq.services.git.worktrees.write_patterns", refuse)
    with pytest.raises(PermissionError):
        manager.create("T01", "Say hi", 1)
    assert not manager.path_for("T01").exists()
    assert git(repo, "branch", "--list", "feat/*") == ""
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_a_repository_with_its_own_sparse_checkout_is_left_as_it_is(
    repo: Path, manager: WorktreeManager
) -> None:
    git(repo, "config", "core.sparseCheckout", "true")
    wt = manager.create("T01", "Say hi", 1)
    assert wt.plan_stays and not hides_plan(wt.path)
    assert (wt.path / ".spoolhq" / "CONTEXT.md").is_file()
    commit_plan(repo, {"CONTEXT.md": "Greet all.\n"})
    assert merge_in(wt.path, "main").changed
    assert (wt.path / ".spoolhq" / "CONTEXT.md").read_text("utf-8") == "Greet all.\n"


def test_without_a_plan_only_the_look_for_one_is_new(
    wt_repo: Path, manager: WorktreeManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = spawned(monkeypatch)
    wt = manager.create("T01", "Say hi", 1)
    write(wt.path, "a.py")
    manager.commit_all(wt, "work")
    merge_in(wt.path, "main")
    start_squash(wt.path, wt.base_sha)
    restore_branch(wt.path, wt.branch)
    assert not [command for command in seen if any("sparse" in arg.lower() for arg in command)]
    # What T157 added to these steps, beside the options.
    new = [c for c in seen if ".spoolhq" in c or {"--no-checkout", "read-tree"} & set(c)]
    assert [command[-5:] for command in new] == [
        ["ls-tree", "--full-tree", "-d", wt.base_sha, ".spoolhq"],
        ["ls-tree", "--full-tree", "-d", "refs/heads/main", ".spoolhq"],
    ]


# --- the options --------------------------------------------------------------------------


def spawned(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    seen: list[list[str]] = []
    real = runner._spawn

    def record(command: list[str], *args: object) -> object:
        seen.append(command)
        return real(command, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(runner, "_spawn", record)
    return seen


WRITING = ["checkout", "switch", "restore", "reset", "merge", "read-tree", "stash", "rebase"]


@pytest.mark.parametrize("name", [*WRITING, "cherry-pick"])
@pytest.mark.parametrize("before", [(), ("--literal-pathspecs",), ("-c", "user.name=merge")])
def test_a_command_that_writes_the_worktree_gets_the_options(
    wt: Worktree, repo: Path, monkeypatch: pytest.MonkeyPatch, name: str, before: tuple[str, ...]
) -> None:
    seen = spawned(monkeypatch)
    for folder in (wt.path, repo):
        run_git([*before, name, "-h"], folder)
    inside, outside = (list(sparse.OPTIONS) == c[-len(before) - 6 : -len(before) - 2] for c in seen)
    assert inside and not outside


@pytest.mark.parametrize("args", [["add", "-A"], ["status"], ["commit", "-h"], ["-c", "x.y=reset"]])
def test_other_commands_do_not(
    wt: Worktree, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    seen = spawned(monkeypatch)
    run_git(args, wt.path)
    assert not [arg for arg in seen[0] if "sparse" in arg]


@pytest.mark.parametrize("content", [b"/*\n!/.spoolhq/\n", b"# SpoolHQ's\n", b"", None])
def test_someone_elses_pattern_file_is_not_ours(wt: Worktree, content: bytes | None) -> None:
    folder = sparse.own_git_folder(wt.path)
    assert folder is not None
    (folder / "info" / "sparse-checkout").unlink()
    if content is not None:
        (folder / "info" / "sparse-checkout").write_bytes(content)
    assert not hides_plan(wt.path)
    assert sparse.sparse_options(["merge"], wt.path) == ()


@pytest.mark.parametrize("content", [b"gitdir: \0\n", b"gitdir: nowhere\n", b"\xff", b""])
def test_a_git_file_that_leads_nowhere_hides_nothing(wt: Worktree, content: bytes) -> None:
    write_git_file(wt.path, content)
    assert not hides_plan(wt.path)
    with pytest.raises(FileNotFoundError):
        sparse.write_patterns(wt.path)


# --- each step ----------------------------------------------------------------------------


def move_main(repo: Path) -> None:
    changes = {"CONTEXT.md": "Greet all.\n", "tickets/T01-x.md": None, "tickets/T03-x.md": "3\n"}
    commit_plan(repo, changes)


def test_every_step_keeps_the_plan_off_the_disk_and_in_the_commits(
    repo: Path, manager: WorktreeManager, wt: Worktree
) -> None:
    tree, base = wt.path, wt.base_sha
    write(tree, "a.py")
    assert manager.commit_all(wt, "work") is not None
    assert_hidden(tree, base)

    move_main(repo)
    assert merge_in(tree, "main").changed
    assert not (tree / ".spoolhq").exists()
    restore_branch(tree, wt.branch)  # aborts the merge
    assert_hidden(tree, base)

    assert merge_in(tree, "main").changed
    conclude_merge(tree, "merge", without=".spoolhq")
    assert_hidden(tree)
    undo_merge(tree)
    assert_hidden(tree, base)

    merge_in(tree, "main")
    conclude_merge(tree, "merge", without=".spoolhq")
    main = git(repo, "rev-parse", "main").strip()
    assert start_squash(tree, main) == ["a.py"]
    unstage(tree, main, ["a.py"])
    git(tree, "add", "a.py")
    commit_staged(tree, "squash")
    assert git(tree, "diff", "--name-only", "main", "HEAD").split() == ["a.py"]
    assert_hidden(tree)
    restore_branch(tree, wt.branch)  # back from the squash
    assert_hidden(tree)
    manager.teardown(wt)
    assert not tree.exists() and git(repo, "status", "--porcelain") == ""


def test_the_folder_is_cleared_in_the_middle_of_a_merge_too(repo: Path, wt: Worktree) -> None:
    write(wt.path, "a.py")
    git(wt.path, "add", "a.py")
    git(wt.path, "commit", "--quiet", "-m", "work")
    move_main(repo)
    merge_in(wt.path, "main")
    write(wt.path, ".spoolhq/tickets/T03-x.md")
    assert empty_plan_folder(wt.path) == [".spoolhq/tickets/T03-x.md"]
    hide_plan(wt.path)
    conclude_merge(wt.path, "merge")
    assert_hidden(wt.path)  # main's changes to the plan weren't undone


@pytest.mark.parametrize("hidden", [True, False], ids=["hidden", "as before"])
def test_a_conflict_in_the_plan_takes_mains_side(
    repo: Path, manager: WorktreeManager, hidden: bool
) -> None:
    if not hidden:
        git(repo, "config", "core.sparseCheckout", "true")
    tree = manager.create("T01", "Say hi", 1).path
    write(tree, ".spoolhq/CONTEXT.md", "Mine.\n")
    write(tree, ".spoolhq/tickets/T01-x.md", "mine\n")
    write(tree, "README.md", "# mine\n")
    git(tree, "add", "-A")
    git(tree, "commit", "--quiet", "-m", "from before the guards")
    if hidden:
        empty_plan_folder(tree)
        hide_plan(tree)
    move_main(repo)
    assert merge_in(tree, "main").conflicts == ()
    conclude_merge(tree, "merge", without=".spoolhq")
    assert plan(tree) == plan(tree, "main")
    assert git(tree, "status", "--porcelain") == "" and hidden != (tree / ".spoolhq").exists()

    write(tree, "README.md", "# mine again\n")
    git(tree, "commit", "--quiet", "-am", "readme")
    write(repo, "README.md", "# theirs\n")
    git(repo, "commit", "--quiet", "-am", "readme")
    assert merge_in(tree, "main").conflicts == ("README.md",)


# --- what turns up there ------------------------------------------------------------------


def added(tree: Path) -> str:
    write(tree, ".spoolhq/new.md")
    return ".spoolhq/new.md"


def overwritten(tree: Path) -> str:
    write(tree, ".spoolhq/CONTEXT.md", "Mine.\n")
    return ".spoolhq/CONTEXT.md"


def only_a_folder(tree: Path) -> str:
    (tree / ".spoolhq" / "empty").mkdir(parents=True)
    return ".spoolhq"


def a_file(tree: Path) -> str:
    write(tree, ".spoolhq")
    return ".spoolhq"


@pytest.mark.parametrize("act", [added, overwritten, only_a_folder, a_file])
def test_what_is_written_there_goes(wt: Worktree, act: Callable[[Path], str]) -> None:
    name = act(wt.path)
    assert empty_plan_folder(wt.path) == [name]
    hide_plan(wt.path)
    git(wt.path, "add", "-A")
    assert_hidden(wt.path)
    assert empty_plan_folder(wt.path) == []


def test_the_mark_that_git_drops_comes_back(wt: Worktree) -> None:
    write(wt.path, ".spoolhq/CONTEXT.md")
    run_git(["reset", "--quiet", "HEAD"], wt.path)  # git sees the file and drops its mark
    (wt.path / ".spoolhq" / "CONTEXT.md").unlink()
    (wt.path / ".spoolhq").rmdir()
    assert git(wt.path, "status", "--porcelain").split() == ["D", ".spoolhq/CONTEXT.md"]  # the trap
    assert empty_plan_folder(wt.path) == []
    hide_plan(wt.path)
    git(wt.path, "add", "-A")
    assert_hidden(wt.path)


@pytest.mark.usefixtures("symlinks")
@pytest.mark.parametrize("inside", [False, True])
def test_a_link_goes_and_its_target_stays(wt: Worktree, tmp_path: Path, inside: bool) -> None:
    outside = tmp_path / "outside"
    write(outside, "kept.md")
    link = wt.path / ".spoolhq" / "in" if inside else wt.path / ".spoolhq"
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(outside, target_is_directory=True)
    assert empty_plan_folder(wt.path) == [link.relative_to(wt.path).as_posix()]
    hide_plan(wt.path)
    assert_hidden(wt.path)
    assert (outside / "kept.md").read_bytes() == b"x\n"


@pytest.mark.parametrize("name", ["stuck.md", None])
def test_what_cannot_be_removed_names_its_path(
    wt: Worktree, monkeypatch: pytest.MonkeyPatch, name: str | None
) -> None:
    write(wt.path, ".spoolhq/stuck.md")

    def refuse(path: Path) -> None:
        raise PermissionError(13, "Permission denied", str(path / name) if name else None)

    monkeypatch.setattr(plan_folder, "remove_path", refuse)
    where = r"\.spoolhq/stuck\.md" if name else r"\.spoolhq"
    with pytest.raises(PlanFolderError, match=f"^cannot remove {where}: Permission denied$"):
        empty_plan_folder(wt.path)


def test_a_worktree_that_shows_the_plan_is_never_cleared(repo: Path) -> None:
    write(repo, ".spoolhq/new.md")
    assert empty_plan_folder(repo) == [] and (repo / ".spoolhq" / "new.md").is_file()


# --- SpoolHQ's own commits ----------------------------------------------------------------


def test_the_plan_is_committed_when_gitignore_covers_it(repo: Path) -> None:
    write(repo, ".gitignore", ".*\n*.tmp\n")
    git(repo, "add", "--force", ".gitignore")
    git(repo, "commit", "--quiet", "-m", "ignore")
    files = {".spoolhq/tickets/T09-x.md": b"nine\n", ".spoolhq/tickets/T01-x.md": None}
    assert commit_files(repo, "main", files, "docs: plan") is not None
    changed = git(repo, "diff", "--name-status", "main^", "main").split()
    assert changed == ["D", ".spoolhq/tickets/T01-x.md", "A", ".spoolhq/tickets/T09-x.md"]
    assert git(repo, "status", "--porcelain") == ""


def test_the_copy_that_commits_the_plan_has_it_under_the_users_sparse_checkout(repo: Path) -> None:
    git(repo, "sparse-checkout", "set", "--no-cone", "/*", "!/.spoolhq/")
    assert not (repo / ".spoolhq").exists()
    files = {".spoolhq/CONTEXT.md": b"Greet all.\n", ".spoolhq/tickets/T01-x.md": None}
    assert commit_files(repo, "main", files, "docs: plan") is not None
    assert git(repo, "show", "main:.spoolhq/CONTEXT.md") == "Greet all.\n"
    assert not (repo / ".spoolhq").exists() and git(repo, "status", "--porcelain") == ""


def test_hiding_reports_a_git_that_fails(wt: Worktree) -> None:
    folder = sparse.own_git_folder(wt.path)
    assert folder is not None
    (folder / "index.lock").touch()
    with pytest.raises(GitError, match="git reset failed"):
        hide_plan(wt.path)

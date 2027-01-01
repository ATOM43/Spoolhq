"""``.spoolhq/`` as it is in the default branch's commit (T136)."""

from pathlib import Path

import pytest

from spoolhq.services.git import runner as git_runner
from spoolhq.services.projects import ProjectError, load_project, template_description
from spoolhq.services.projects.committed import read_committed
from spoolhq.services.stack import Setup, read_setup
from tests.conftest import patch_module, run_git, set_identity
from tests.repo_plan import (
    LINK,
    SUBMODULE,
    commit_plan,
    commit_special,
    make_repo_project,
    ticket_text,
)

SETUP = Setup(ticket="T01", languages=("python",), dependencies={"python": ()})
GIT_COMMANDS = ("for-each-ref", "ls-tree", "cat-file", "rev-parse")


def count_git(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The git commands that run from now on."""
    calls: list[str] = []
    real = git_runner.subprocess.run

    def counting(command: list[str], **kwargs: object) -> object:
        calls.append(next(arg for arg in command if arg in GIT_COMMANDS))
        return real(command, **kwargs)  # type: ignore[call-overload]

    patch_module(monkeypatch, git_runner, "subprocess", run=counting)
    return calls


@pytest.fixture
def repo(git_repo: Path) -> Path:
    set_identity(git_repo)
    return git_repo


def test_only_the_plans_own_files_are_read(repo: Path) -> None:
    files = {
        "project.yaml": "limits: {}\n",
        "CONTEXT.md": "spec\r\n",
        "tickets/T02-b.md": ticket_text("T02"),
        "tickets/T01-a.md": ticket_text("T01"),
        "features/F01-x.md": "x",
        "bugs/B01-x.md": "x",
    }
    others = {
        "tickets/.T03-hidden.md": "x",
        "tickets/notes.txt": "x",
        "tickets/old/T04-deep.md": "x",
        "features/.F02-hidden.md": "x",
        "features/old/F03-deep.md": "x",
        "bugs/.B02-hidden.md": "x",
        "notes/N01-x.md": "x",
    }
    commit = commit_plan(repo, {**files, **others})
    plan = read_committed(repo, "main")
    assert plan.commit == commit
    assert plan.files == {name: text.encode() for name, text in files.items()}
    assert plan.refused == {}
    assert plan.ticket_names() == ["T01-a.md", "T02-b.md"]
    assert plan.brief_paths() == ["features/F01-x.md", "bugs/B01-x.md"]


@pytest.mark.parametrize(
    ("content", "why"),
    [
        (b"x" * (1024 * 1024 + 1), "is over 1 MB"),
        (b"ab\xff", "not UTF-8 text (invalid byte at offset 2)"),
        (LINK, "is a link, and links are not followed"),
        (SUBMODULE, "is a submodule, which is not read"),
    ],
    ids=["large", "not text", "link", "submodule"],
)
def test_a_refused_ticket_is_named_and_the_others_are_read(
    repo: Path, content: bytes | str, why: str
) -> None:
    commit_plan(repo, {"tickets/T02-b.md": "fine"})
    if isinstance(content, bytes):
        commit_plan(repo, {"tickets/T01-a.md": content})
    else:
        commit_special(repo, ".spoolhq/tickets/T01-a.md", content, "../../../secret.md")
    plan = read_committed(repo, "main")
    assert plan.ticket_names() == ["T01-a.md", "T02-b.md"]
    assert plan.problems() == []
    assert plan.read("tickets/T02-b.md") == b"fine"
    with pytest.raises(ProjectError) as caught:
        plan.read("tickets/T01-a.md")
    assert str(caught.value) == f".spoolhq/tickets/T01-a.md: {why}"


def test_a_name_with_a_line_break_is_quoted(repo: Path) -> None:
    commit_special(repo, ".spoolhq/tickets/T01-a\nb.md", LINK, "x")
    with pytest.raises(ProjectError) as caught:
        read_committed(repo, "main").read("tickets/T01-a\nb.md")
    assert "\n" not in str(caught.value)


def test_a_hundred_tickets_take_three_git_calls_and_then_one(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit_plan(repo, {"project.yaml": ""})
    read_committed(repo, "main")  # git's folder is asked for once per process and repository
    commit_plan(repo, {f"tickets/T{n}-x.md": ticket_text(f"T{n}") for n in range(10, 110)})
    calls = count_git(monkeypatch)
    assert len(read_committed(repo, "main").ticket_names()) == 100
    assert calls == ["for-each-ref", "ls-tree", "cat-file"]
    calls.clear()
    assert len(read_committed(repo, "main").ticket_names()) == 100
    assert calls == ["for-each-ref"]


def grow(repo: Path, files: dict[str, str | bytes], times: int) -> None:
    """Commit ``files`` in ``times`` folders below ``.spoolhq/features/``, which isn't read."""
    commit_plan(repo, {f"features/0/{name}": content for name, content in files.items()})
    tree = run_git(repo, "rev-parse", "HEAD:.spoolhq/features/0").strip()
    for n in range(1, times):
        run_git(repo, "read-tree", f"--prefix=.spoolhq/features/{n}/", tree)
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", "more")
    run_git(repo, "reset", "--quiet", "--hard")


@pytest.mark.parametrize(
    ("files", "times", "message"),
    [
        ({f"{n}.md": "x" for n in range(200)}, 10, "has 2,001 files, at most 2,000"),
        ({"a.md": b"x" * (10 * 1024 * 1024)}, 5, "has 51 MB, at most 50 MB"),
    ],
    ids=["files", "size"],
)
def test_a_plan_that_is_too_large_as_a_whole_is_not_read(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    files: dict[str, str | bytes],
    times: int,
    message: str,
) -> None:
    grow(repo, files, times)
    assert read_committed(repo, "main").problems() == []  # exactly the limit
    commit_plan(repo, {"CONTEXT.md": "x"})
    calls = count_git(monkeypatch)
    plan = read_committed(repo, "main")
    assert plan.problems() == [f".spoolhq/: {message}"]
    assert plan.files == {} and plan.ticket_names() == []
    assert calls == ["for-each-ref", "ls-tree"]  # no content
    with pytest.raises(ProjectError, match=message):
        plan.read("CONTEXT.md")


@pytest.mark.parametrize("name", ["TEMPLATE.md", "setup.json"])
def test_a_damaged_extra_only_fails_itself(repo: Path, projects_dir: Path, name: str) -> None:
    workspace = make_repo_project(repo, projects_dir, {"project.yaml": "", name: b"\xff"})
    assert load_project("demo", projects_dir=projects_dir).name == "demo"
    assert read_setup(workspace) is None
    if name == "TEMPLATE.md":
        with pytest.raises(ProjectError, match=r"\.spoolhq/TEMPLATE\.md: not UTF-8"):
            template_description("demo", projects_dir=projects_dir)
    commit_special(repo, f".spoolhq/{name}", LINK, "../elsewhere")
    assert load_project("demo", projects_dir=projects_dir).name == "demo"
    assert read_setup(workspace) is None


def test_the_template_and_the_setup_come_from_the_commit(repo: Path, projects_dir: Path) -> None:
    workspace = make_repo_project(repo, projects_dir, {"TEMPLATE.md": "Ours.\n"})
    (workspace / "TEMPLATE.md").write_text("mine", encoding="utf-8")
    assert template_description("demo", projects_dir=projects_dir) == "Ours.\n"
    assert read_setup(workspace) is None
    text = SETUP.model_dump_json()
    commit_plan(repo, {"setup.json": text, "TEMPLATE.md": None})
    assert read_setup(workspace) == SETUP
    assert template_description("demo", projects_dir=projects_dir) is None

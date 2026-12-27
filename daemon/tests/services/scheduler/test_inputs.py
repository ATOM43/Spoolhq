"""``inputs`` (T131): the path rules, and whether each file is on the default branch."""

import os
from pathlib import Path

import pytest

from spoolhq.services.projects import load_project
from spoolhq.services.scheduler import (
    CommittedFiles,
    NewTicket,
    create_ticket,
    input_problems,
    save_warnings,
)
from spoolhq.services.tickets import parse_ticket, path_problem, path_problems, render_ticket
from tests.conftest import commit_file, run_git

BARE = "---\nid: T01\ntitle: One\nphase: 0\nstatus: ready\nestimate_h: 1\n"


def test_a_ticket_without_inputs_keeps_its_file() -> None:
    text = BARE + "---\n\nBody\n"
    ticket = parse_ticket(text, "T01-one.md")
    ticket.meta.inputs = []
    assert render_ticket(ticket) == text


def test_the_field_is_read_and_written(workspace: Path, projects_dir: Path) -> None:
    new = NewTicket(title="Import", done_when="- [ ] ok", inputs=["data/runs/", "docs/a b.md"])
    ticket = create_ticket("demo", new, projects_dir=projects_dir)
    assert ticket.meta.inputs == ["data/runs", "docs/a b.md"]
    assert "inputs:" in render_ticket(ticket)
    plain = create_ticket(
        "demo", NewTicket(title="Plain", done_when="- [ ] ok"), projects_dir=projects_dir
    )
    assert "inputs" not in render_ticket(plain)


@pytest.mark.parametrize("path", ["data/a.csv", "README.md", "app/[id]/page.tsx", "a b/ü.txt"])
def test_good_paths(path: str) -> None:
    assert path_problem(path) is None


@pytest.mark.parametrize(
    "path",
    ["", "/etc/passwd", "../x", "a/../b", "a//b", "a/", "./a", "a\\b", "C:/x", "a\nb", " a",
     "data/*.csv", "a?", "x" * 501],
)  # fmt: skip
def test_bad_paths(path: str) -> None:
    assert path_problem(path) is not None


def test_at_most_thirty_and_each_once() -> None:
    assert path_problems([f"f{n}" for n in range(30)]) == []
    assert "at most 30" in path_problems([f"f{n}" for n in range(31)])[0]
    assert path_problems(["a", "a"]) == ["'a' is listed more than once"]


@pytest.fixture
def files(git_repo: Path, git_identity: None) -> Path:
    commit_file(git_repo, "data/a.csv", "1\n", "a")
    commit_file(git_repo, "data/empty.csv", "", "empty")
    commit_file(git_repo, "kept/.gitkeep", "", "keep")
    commit_file(git_repo, "filled/.gitkeep", "x", "keep")
    commit_file(git_repo, "filled/deep/b.csv", "1\n", "b")
    (git_repo / "data" / "new.csv").write_text("1\n", encoding="utf-8")
    (git_repo / "data" / "empty-new.csv").write_text("", encoding="utf-8")
    (git_repo / "runs").mkdir()
    (git_repo / "runs" / "r1.csv").write_text("1\n", encoding="utf-8")
    (git_repo / "hollow").mkdir()
    return git_repo


@pytest.mark.parametrize(
    ("path", "state"),
    [
        ("data/a.csv", None),
        ("data", None),
        ("filled", None),
        ("filled/deep", None),
        ("data/empty.csv", "empty"),
        ("kept", "empty"),
        ("data/new.csv", "uncommitted"),
        ("runs", "uncommitted"),
        ("data/empty-new.csv", "empty"),
        ("hollow", "empty"),
        ("data/gone.csv", "missing"),
        ("data/a.csv/x", "missing"),
        ("template/x.py", None),
    ],
)
def test_where_a_file_is(files: Path, path: str, state: str | None) -> None:
    found = CommittedFiles(files, "main", {"template/x.py": 3}).problem(path)
    assert found == state


@pytest.mark.usefixtures("symlinks")
def test_a_symlink_never_leads_out_of_the_repository(files: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.csv").write_text("1\n", encoding="utf-8")
    links = {
        "out.csv": str(outside / "secret.csv"),
        "up.csv": "../outside/secret.csv",
        "outdir": str(outside),
        "in.csv": "data/a.csv",
        "indir": "filled",
        "loop": "loop",
    }
    for name, target in links.items():
        os.symlink(target, files / name)
    run_git(files, "add", *links)
    run_git(files, "commit", "--quiet", "-m", "links")
    os.symlink(outside, files / "waiting")
    found = CommittedFiles(files, "main")
    paths = ["out.csv", "up.csv", "outdir/secret.csv", "loop", "waiting/secret.csv"]
    assert [found.problem(p) for p in paths] == ["missing"] * 5
    assert [found.problem(p) for p in ("in.csv", "indir/deep/b.csv", "indir")] == [None] * 3


def test_only_the_default_branch_counts(files: Path) -> None:
    run_git(files, "switch", "--quiet", "-c", "other")
    commit_file(files, "side.csv", "1\n", "side")
    assert CommittedFiles(files, "main").problem("side.csv") == "uncommitted"


def test_each_path_once_with_its_tickets(workspace: Path, projects_dir: Path, files: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    tickets = [
        parse_ticket(BARE.replace("T01", i) + f"inputs: [{p}]\n---\n", f"{i}-one.md")
        for i, p in (("T01", "x.csv, data/a.csv"), ("T02", "x.csv"), ("T03", "data/new.csv"))
    ]
    assert [(p.path, p.state, p.ticket_ids) for p in input_problems(tickets, settings)] == [
        ("x.csv", "missing", ("T01", "T02")),
        ("data/new.csv", "uncommitted", ("T03",)),
    ]
    assert save_warnings("demo", tickets[2].meta, projects_dir=projects_dir) == [
        "inputs: 'data/new.csv' is there, but not committed. Add the file and commit it before"
        " the ticket starts"
    ]
    assert save_warnings("nope", tickets[2].meta, projects_dir=projects_dir) == []

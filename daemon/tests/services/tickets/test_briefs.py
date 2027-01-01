"""Feature briefs: what a file may hold, which of several counts, ids and states."""

from datetime import date
from pathlib import Path

import pytest

from spoolhq.services.projects import init_project, open_plan
from spoolhq.services.tickets import (
    Ticket,
    TicketError,
    TicketValidationError,
    brief_text,
    briefs_of,
    feature_state,
    find_brief,
    new_brief,
    next_brief_id,
    parse_brief,
    parse_ticket,
)
from tests.repo_plan import LINK, commit_plan, commit_special, make_repo_project

DAY = date(2027, 1, 2)
TEXT = "---\nid: {}\ntitle: {}\ncreated: 2027-01-02\n---\n\n{}\n"


def brief(feature_id: str = "F01", title: str = "Reminders", text: str = "Remind them.") -> str:
    return TEXT.format(feature_id, title, text)


def ticket(number: int, status: str, feature: str | None = "F01") -> Ticket:
    named = f"feature: {feature}\n" if feature else ""
    text = (
        f"---\nid: T{number:02d}\ntitle: A\nphase: 0\nstatus: {status}\n{named}estimate_h: 1\n---\n"
    )
    return parse_ticket(text, f"T{number:02d}-a.md")


@pytest.fixture
def folder(git_repo: Path, projects_dir: Path) -> Path:
    path = init_project("demo", git_repo, projects_dir=projects_dir).path / "features"
    path.mkdir()
    return path


def write(folder: Path, name: str, text: str | bytes) -> None:
    (folder / name).write_bytes(text if isinstance(text, bytes) else text.encode())


def test_a_new_brief_reads_back() -> None:
    made = new_brief("F01", "  Loan: reminders ", "\n\nOne.\r\n\r\n- two\r\n\n", DAY)
    assert made.source == TEXT.format("F01", "'Loan: reminders'", "One.\n\n- two").encode()
    assert (made.file_name, made.title) == ("F01-loan-reminders.md", "Loan: reminders")
    assert (made.created, made.text) == (DAY, "One.\n\n- two")
    assert made.task == "# Loan: reminders\n\nOne.\n\n- two"
    assert parse_brief(made.source, made.path) == made


def test_crlf_says_the_same() -> None:
    unix = parse_brief(brief(text="a\n\nb").encode(), "features/F01-x.md")
    windows = parse_brief(brief(text="a\n\nb").replace("\n", "\r\n").encode(), "features/F01-x.md")
    assert (windows.text, windows.digest) == (unix.text, unix.digest)
    assert windows.source != unix.source


def test_the_limits() -> None:
    new_brief("F01", "x" * 80, "x" * 20_000, DAY)
    for title, text, why in (
        ("x" * 81, "x", "title: must be one line of at most 80 characters"),
        ("a\nb", "x", "title: must be one line of at most 80 characters"),
        (" ", "x", "title: must not be empty"),
        ("x", " \n\t\n", "the text must not be empty"),
        ("x", "x" * 20_001, "the text has 20,001 characters, at most 20,000"),
    ):
        with pytest.raises(TicketValidationError, match=why):
            new_brief("F01", title, text, DAY)


@pytest.mark.parametrize(
    ("name", "data", "why"),
    [
        ("F01.md", brief().encode(), "file name must be"),
        ("F1-x.md", brief("F1").encode(), "id: must be F or B followed by at least 2 digits"),
        ("F02-x.md", brief().encode(), "'F01' does not match the file name prefix 'F02'"),
        ("F01-x.md", b"no frontmatter", "must start with a '---' line"),
        ("F01-x.md", b"---\n- a\n---\nx", "must be a mapping of fields"),
        ("F01-x.md", b"---\nid: F01\n---\nx", "title: "),
        ("F01-x.md", brief().replace("2027-01-02", "soon").encode(), "created: "),
        ("F01-x.md", brief().replace("---\n\n", "status: done\n---\n\n").encode(), "status: "),
        ("F01-x.md", b"---\nid: &a F01\ntitle: *a\n---\nx", "alias"),
        ("F01-x.md", b"---\nid: \xff", "not UTF-8 text"),
    ],
)
def test_a_damaged_brief_says_why(name: str, data: bytes, why: str) -> None:
    with pytest.raises(TicketValidationError, match=why):
        parse_brief(data, f"features/{name}")


def test_ids_count_on_from_every_place(folder: Path, projects_dir: Path, git_repo: Path) -> None:
    plan = open_plan("demo", projects_dir=projects_dir)
    assert next_brief_id(plan, []) == "F01"
    write(folder, "F01-a.md", brief())
    write(folder, "F04-a.md", b"damaged")  # its number is taken all the same
    assert next_brief_id(plan, []) == "F05"
    assert next_brief_id(plan, [ticket(1, "done", "F07")]) == "F08"  # its brief was deleted
    write(folder, "F99-a.md", brief("F99"))
    assert next_brief_id(plan, []) == "F100"


def test_only_the_damaged_one_fails(folder: Path, projects_dir: Path) -> None:
    write(folder, "F10-j.md", brief("F10"))
    write(folder, "F02-b.md", brief("F02"))
    write(folder, "F03-c.md", b"\xff")
    write(folder, "F04-one.md", brief("F04"))
    write(folder, "F04-two.md", brief("F04"))
    plan = open_plan("demo", projects_dir=projects_dir)
    found = briefs_of(plan)
    assert [b.id for b in found.briefs] == ["F02", "F10"]
    assert [f.file_name for f in found.invalid] == [
        f"features/{name}" for name in ("F03-c.md", "F04-one.md", "F04-two.md")
    ]
    with pytest.raises(TicketError, match="more than one file for F04"):
        find_brief(plan, "F04")
    with pytest.raises(TicketError, match="^no feature F09 in project 'demo'$"):
        find_brief(plan, "F09")
    assert brief_text(plan, "F02") == "# Reminders\n\nRemind them."
    assert [brief_text(plan, i) for i in (None, "F03", "F04", "F09")] == [None] * 4


@pytest.mark.integration
@pytest.mark.parametrize("place", ["machine", "repository"])
def test_both_kinds_side_by_side(git_repo: Path, projects_dir: Path, place: str) -> None:
    """Each kind has its own numbers, and a damaged one fails only itself."""
    report = "## What happened\n\nIt is lost.\n\n## What should have happened\n\nIt is found."
    files: dict[str, str | bytes] = {
        "features/F01-a.md": brief("F01"),
        "features/F02-b.md": b"\xff",
        "features/F03-c.md": brief("B03", text=report),  # a bug among the features
        "bugs/B01-a.md": brief("B01", text=report),
        "bugs/B02-b.md": brief("B02"),  # without its sections
        "bugs/B04-d.md": brief("B04", text=report),
    }
    if place == "repository":
        make_repo_project(git_repo, projects_dir, {"project.yaml": "", **files})
    else:
        workspace = init_project("demo", git_repo, projects_dir=projects_dir).path
        for name, data in files.items():
            (workspace / name).parent.mkdir(exist_ok=True)
            write(workspace, name, data)
    plan = open_plan("demo", projects_dir=projects_dir)
    found = briefs_of(plan)
    assert [(b.id, b.kind, b.path) for b in found.briefs] == [
        ("F01", "feature", "features/F01-a.md"),
        ("B01", "bug", "bugs/B01-a.md"),
        ("B04", "bug", "bugs/B04-d.md"),
    ]
    assert [Path(file.file_name).name for file in found.invalid] == [
        "F02-b.md",
        "F03-c.md",
        "B02-b.md",
    ]
    assert found.briefs[1].task == f"# Bug: Reminders\n\n{report}"
    assert found.briefs[0].report is None and found.briefs[1].report is not None
    named = [ticket(1, "done", "B07"), ticket(2, "done", "F05")]
    assert [next_brief_id(plan, t, kind) for t in ([], named) for kind in ("feature", "bug")] == [
        "F04",
        "B05",
        "F06",
        "B08",
    ]
    with pytest.raises(TicketError, match="^no bug B09 in project 'demo'$"):
        find_brief(plan, "B09")


@pytest.mark.integration
def test_briefs_in_the_repository(git_repo: Path, projects_dir: Path) -> None:
    files = {"project.yaml": "", "features/F02-b.md": brief("F02"), "features/F03-c.md": b"\xff"}
    workspace = make_repo_project(git_repo, projects_dir, files)
    commit_special(git_repo, ".spoolhq/features/F05-link.md", LINK, "/etc/hosts")
    folder = workspace / "features"
    folder.mkdir()
    write(folder, "F02-b.md", brief("F02").replace("\n", "\r\n"))  # left from its approval
    write(folder, "F06-mine.md", brief("F06"))

    def found() -> tuple[list[tuple[str, bool]], list[str]]:
        listing = briefs_of(open_plan("demo", projects_dir=projects_dir))
        errors = [error for file in listing.invalid for error in file.errors]
        return [(b.id, b.committed) for b in listing.briefs], errors

    briefs, errors = found()
    assert briefs == [("F02", True), ("F06", False)]
    assert ".spoolhq/features/F03-c.md: not UTF-8" in errors[0]
    assert ".spoolhq/features/F05-link.md: is a link" in errors[1]
    assert next_brief_id(open_plan("demo", projects_dir=projects_dir), []) == "F07"

    # A teammate's brief took the number of a draft: the repository's counts.
    commit_plan(git_repo, {"features/F06-theirs.md": brief("F06", "Theirs")})
    briefs, errors = found()
    assert briefs == [("F02", True), ("F06", True)]
    assert "the repository has another F06 by now, 'F06-theirs.md'" in errors[-1]


@pytest.mark.integration
def test_a_file_in_the_folders_place_fails_only_the_briefs(
    git_repo: Path, projects_dir: Path
) -> None:
    make_repo_project(git_repo, projects_dir, {"project.yaml": "", "features": "x"})
    plan = open_plan("demo", projects_dir=projects_dir)
    assert plan.committed is not None
    assert plan.committed.problems() == []
    assert plan.committed.refusals() == [".spoolhq/features: is a file, not a folder"]
    assert briefs_of(plan).briefs == []


def test_the_state_comes_from_the_tickets() -> None:
    other = ticket(9, "done", "F02")
    assert feature_state("F01", [other]) == "draft"
    assert feature_state("F01", [other, ticket(1, "draft")]) == "draft"
    for status in ("ready", "running", "blocked", "awaiting_approval"):
        assert feature_state("F01", [ticket(1, "done"), ticket(2, status)]) == "open"
    assert feature_state("F01", [ticket(1, "done"), ticket(2, "draft")]) == "open"
    assert feature_state("F01", [ticket(1, "done"), ticket(2, "done")]) == "done"


def test_a_ticket_names_a_feature_or_nothing() -> None:
    assert ticket(1, "draft", None).meta.feature is None
    with pytest.raises(TicketValidationError, match="feature: must be F or B followed by"):
        ticket(1, "draft", "T01")

"""services/context: reading DECISIONS.md as a full log or as an index of area files."""

import logging
import os
import shutil
from pathlib import Path

import pytest

from spoolhq.core.repo_files import MAX_READ_BYTES
from spoolhq.services.context import build_implementer_prompt, read_repo_docs
from spoolhq.services.notes import OWN
from tests.conftest import run_git
from tests.services.context.conftest import (
    CONTEXT_FIXTURES,
    EXPECTED_DIR,
    block,
    fixture_inputs,
    read_text,
)

AREA = "docs/decisions/core.md"


def entry(number: int) -> str:
    return f"{number}. **Decision {number}** (T{number:02d}). Because reason {number}."


def write_split(repo: Path, numbers: range, *, area: str = AREA) -> None:
    (repo / "docs" / "decisions").mkdir(parents=True, exist_ok=True)
    index = [f"{n:03d} · Decision {n} · {area}" for n in numbers]
    (repo / "DECISIONS.md").write_text(
        "# Decisions\n\nHow to use.\n\n" + "\n".join(index) + "\n", encoding="utf-8"
    )
    (repo / area).write_text(
        "# Core\n\n" + "\n".join(entry(n) for n in numbers) + "\n", encoding="utf-8"
    )


def decisions_block(repo: Path) -> str:
    docs = read_repo_docs(repo, 20)
    fenced = block(build_implementer_prompt(fixture_inputs(repo_docs=docs)).text, "decisions")
    lines = fenced.splitlines()
    assert lines[0] == lines[-1] == "```"
    return "\n".join(lines[1:-1])


def test_split_layout_gives_the_last_20_entries_in_full_and_in_order(tmp_path: Path) -> None:
    write_split(tmp_path, range(1, 26))
    # Entries spread over two area files, listed in number order in the index.
    other = "docs/decisions/agents.md"
    (tmp_path / other).write_text(
        entry(26) + "\n  continued on an indented line.\n\nNot part.\n", encoding="utf-8"
    )
    with (tmp_path / "DECISIONS.md").open("a", encoding="utf-8") as file:
        file.write(f"026 · Decision 26 · {other}\n")

    text = decisions_block(tmp_path)

    expected = [entry(n) for n in range(7, 26)] + [entry(26), "  continued on an indented line."]
    assert text.splitlines() == expected
    assert "Decision 6" not in text and "Not part." not in text


def test_entries_follow_number_order_not_index_order(tmp_path: Path) -> None:
    write_split(tmp_path, range(1, 4))
    index = tmp_path / "DECISIONS.md"
    index.write_text(
        "\n".join(reversed(index.read_text(encoding="utf-8").splitlines())) + "\n", encoding="utf-8"
    )

    docs = read_repo_docs(tmp_path, 2)

    assert docs.decisions_selected
    assert docs.decisions_md == f"{entry(2)}\n{entry(3)}\n"


def test_single_file_layout_renders_byte_identical_to_the_snapshot(tmp_path: Path) -> None:
    for name in ("CLAUDE.md", "PROGRESS.md", "DECISIONS.md"):
        shutil.copyfile(CONTEXT_FIXTURES / name, tmp_path / name)

    docs = read_repo_docs(tmp_path, 20)
    prompt = build_implementer_prompt(fixture_inputs(repo_docs=docs))

    assert not docs.decisions_selected
    assert docs.decisions_md == read_text(CONTEXT_FIXTURES / "DECISIONS.md")
    # implementer_initial.md was recorded before this change.
    assert prompt.text == read_text(EXPECTED_DIR / "implementer_initial.md")


def test_missing_notes_are_none(tmp_path: Path) -> None:
    docs = read_repo_docs(tmp_path, 20)
    assert (docs.claude_md, docs.progress_md, docs.decisions_md) == (None, None, None)


def test_missing_area_file_and_entry_keep_the_title_with_one_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write_split(tmp_path, range(1, 4))
    with (tmp_path / "DECISIONS.md").open("a", encoding="utf-8") as file:
        file.write("004 · Decision 4 · docs/decisions/gone.md\n")
    (tmp_path / AREA).write_text(
        entry(1) + "\n" + entry(3) + "\n", encoding="utf-8"
    )  # 2 is missing

    with caplog.at_level(logging.WARNING):
        docs = read_repo_docs(tmp_path, 20)

    assert docs.decisions_md == (
        f"{entry(1)}\n002 · Decision 2 · {AREA}\n{entry(3)}\n"
        "004 · Decision 4 · docs/decisions/gone.md\n"
    )
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "2 (docs/decisions/core.md), 4 (docs/decisions/gone.md)" in warnings[0].getMessage()


def outside_paths(repo: Path, secret: Path) -> list[str]:
    paths = ["../secret.md", str(secret), "docs\\..\\..\\secret.md", "C:secret.md"]
    link = repo / "docs" / "link.md"
    try:
        os.symlink(secret, link)
    except OSError:  # Windows without the symlink privilege
        return paths
    return [*paths, "docs/link.md"]


def test_paths_outside_the_repo_are_never_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    write_split(repo, range(1, 2))
    secret = tmp_path / "secret.md"
    secret.write_text("1. **Secret** do not read.\n", encoding="utf-8")
    paths = outside_paths(repo, secret)
    index = "".join(f"{n:03d} · Decision {n} · {p}\n" for n, p in enumerate(paths, start=2))
    with (repo / "DECISIONS.md").open("a", encoding="utf-8") as file:
        file.write(index)

    read: list[Path] = []
    original = Path.open

    def spy(self: Path, *args: object, **kwargs: object) -> object:
        read.append(self.resolve())
        return original(self, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(Path, "open", spy)
    docs = read_repo_docs(repo, 20)

    assert secret.resolve() not in read
    assert docs.decisions_md is not None and "Secret" not in docs.decisions_md
    assert docs.decisions_md.splitlines()[0] == entry(1)
    assert docs.decisions_md.splitlines()[1:] == index.splitlines()


MARKER = "OUTSIDE-MARKER-7f3a"


@pytest.mark.usefixtures("git_identity")
def test_a_committed_claude_md_symlink_is_skipped_with_a_note(tmp_path: Path) -> None:
    outside = tmp_path / "outside" / "secret.txt"
    outside.parent.mkdir()
    outside.write_text(f"{MARKER}\n", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "--quiet", "--initial-branch=main")
    (repo / "CLAUDE.md").symlink_to(outside)
    run_git(repo, "-c", "core.symlinks=true", "add", "CLAUDE.md")
    run_git(repo, "commit", "--quiet", "-m", "link")

    docs = read_repo_docs(repo, 20)
    prompt = build_implementer_prompt(fixture_inputs(repo_docs=docs))

    note = "[skipped: CLAUDE.md is a symlink in the repository]"
    assert docs.claude_md is None
    assert docs.notes == (f"CLAUDE.md: {note}",)
    assert MARKER not in prompt.text
    assert block(prompt.text, "claude_md") == note
    assert f"CLAUDE.md: {note}" in prompt.cuts


def test_a_huge_decisions_md_is_capped_with_a_note(tmp_path: Path) -> None:
    line = "- a decision line that is not an index line\n"
    (tmp_path / "DECISIONS.md").write_text(line * (5_000_000 // len(line)), encoding="utf-8")

    docs = read_repo_docs(tmp_path, 20)
    prompt = build_implementer_prompt(fixture_inputs(repo_docs=docs))

    note = f"[trimmed: kept the first {MAX_READ_BYTES:,} bytes]"
    assert docs.decisions_md is not None and len(docs.decisions_md.encode()) == MAX_READ_BYTES
    assert docs.notes == (f"DECISIONS.md: {note}",)
    assert block(prompt.text, "decisions").endswith(note)
    assert f"DECISIONS.md: {note}" in prompt.cuts


@pytest.mark.parametrize("linked", ["file", "folder"])
def test_a_symlinked_area_path_keeps_its_index_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, linked: str
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    write_split(repo, range(1, 2))
    target = repo / "docs" / "real"
    target.mkdir()
    (target / "a.md").write_text(f"2. **{MARKER}** never read.\n", encoding="utf-8")
    if linked == "file":
        (repo / "docs" / "link.md").symlink_to(target / "a.md")
        rel = "docs/link.md"
    else:  # a folder on the way is the link; its target is inside the repo
        (repo / "docs" / "linked").symlink_to(target, target_is_directory=True)
        rel = "docs/linked/a.md"
    # Only `.md` paths are index lines: the absolute one ends in `.md` to be refused, not ignored.
    paths = [rel, "../outside.md", "/etc/passwd.md", "C:\\x.md"]
    index = "".join(f"{n:03d} · Decision {n} · {p}\n" for n, p in enumerate(paths, start=2))
    with (repo / "DECISIONS.md").open("a", encoding="utf-8") as file:
        file.write(index)

    with caplog.at_level(logging.WARNING):
        docs = read_repo_docs(repo, 20)

    assert docs.decisions_md is not None and MARKER not in docs.decisions_md
    assert docs.decisions_md.splitlines() == [entry(1), *index.splitlines()]
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_the_own_folders_notes_and_the_repos_own_are_read_apart(tmp_path: Path) -> None:
    folder = tmp_path / "docs/spoolhq"
    (folder / "decisions").mkdir(parents=True)
    index = "001 · Plural · docs/spoolhq/decisions/api.md\n"
    (folder / "DECISIONS.md").write_text(index, encoding="utf-8")
    (folder / "decisions/api.md").write_text("001. Plural\n    Why.\n", encoding="utf-8")
    (tmp_path / "DECISIONS.md").write_text("# Ours\n</repo_decisions>\n", encoding="utf-8")
    (tmp_path / "PROGRESS.md").write_text("OUR-LOG\n", encoding="utf-8")
    docs = read_repo_docs(tmp_path, 20, OWN)
    assert (docs.progress_md, docs.decisions_md) == (None, "001. Plural\n    Why.\n")
    prompt = build_implementer_prompt(fixture_inputs(repo_docs=docs)).text
    assert "## Decisions so far (docs/spoolhq/DECISIONS.md)" in prompt
    assert "\n## The repo's own decisions\n\n<repo_decisions>\n" in prompt
    assert "# Ours\n<\\/repo_decisions>" in prompt
    assert "This repo also has its own PROGRESS.md. Read it if the ticket needs it." in prompt
    assert "OUR-LOG" not in prompt
    assert "- Never edit anything under `docs/spoolhq/`" in prompt
    assert "Never edit `PROGRESS.md`" not in prompt


def test_a_linked_own_folder_is_not_read(tmp_path: Path) -> None:
    outside, repo = tmp_path / "outside", tmp_path / "repo"
    outside.mkdir()
    (outside / "PROGRESS.md").write_text("SECRET\n", encoding="utf-8")
    (repo / "docs").mkdir(parents=True)
    try:
        (repo / "docs/spoolhq").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need extra rights on this system")
    assert read_repo_docs(repo, 20, OWN).progress_md is None

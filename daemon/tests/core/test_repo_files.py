"""``read_repo_text``: a repo file read without following a symlink, up to a cap."""

from pathlib import Path

from spoolhq.core.repo_files import MAX_READ_BYTES, read_repo_text


def test_reads_a_file_and_replaces_bad_bytes(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_bytes(b"ok \xff\n")
    assert read_repo_text(tmp_path / "a.md") == "ok \ufffd\n"


def test_none_for_a_symlink_a_folder_or_nothing(tmp_path: Path) -> None:
    (tmp_path / "real.md").write_text("x", encoding="utf-8")
    (tmp_path / "link.md").symlink_to(tmp_path / "real.md")
    assert [read_repo_text(tmp_path / n) for n in ("link.md", ".", "gone.md")] == [None] * 3


def test_reads_at_most_the_cap(tmp_path: Path) -> None:
    (tmp_path / "big.md").write_bytes(b"a" * (MAX_READ_BYTES + 10))
    assert len(read_repo_text(tmp_path / "big.md") or "") == MAX_READ_BYTES

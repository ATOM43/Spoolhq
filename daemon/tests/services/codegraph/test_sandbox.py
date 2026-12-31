"""Graphify's sandbox: its arguments, and no map without it. What it really keeps in and out
is in ``test_sandbox_real.py``."""

from pathlib import Path

import pytest

from spoolhq.services.codegraph import sandbox
from spoolhq.services.codegraph.errors import NoCodeMap
from tests.conftest import patch_module


@pytest.fixture
def code(tmp_path: Path) -> Path:
    path = tmp_path / "code"
    path.mkdir()
    return path


def test_without_bwrap_there_is_no_map(
    code: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_module(monkeypatch, sandbox, "shutil", which=lambda name: None)
    with pytest.raises(NoCodeMap, match="`bwrap` is not on PATH. Install bubblewrap"):
        sandbox.wrapped(tmp_path / "graphify", code, tmp_path / "out", tmp_path / "home")


def test_a_bwrap_that_cannot_start_is_no_map(
    code: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_module(monkeypatch, sandbox, "shutil", which=lambda name: str(tmp_path / name))
    with pytest.raises(NoCodeMap, match="Graphify's sandbox can't start"):
        sandbox.wrapped(tmp_path / "graphify", code, tmp_path / "out", tmp_path / "home")


def test_system_folders_are_shown_in_the_form_they_have(
    code: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, missing = tmp_path / "lib", tmp_path / "lib64"
    folder.mkdir()
    monkeypatch.setattr(sandbox, "SYSTEM", (str(folder), str(missing)))
    args = sandbox.arguments(tmp_path / "graphify", code, tmp_path / "out", tmp_path / "home")
    at = args.index(str(folder))
    assert args[at - 1 : at + 2] == ["--ro-bind", str(folder), str(folder)]
    assert str(missing) not in args


def test_code_around_the_spoolhq_home_is_refused(code: Path, tmp_path: Path) -> None:
    home = code / ".spoolhq"
    home.mkdir()
    with pytest.raises(NoCodeMap, match="which Graphify may not read"):
        sandbox.arguments(tmp_path / "graphify", code, tmp_path / "out", home)

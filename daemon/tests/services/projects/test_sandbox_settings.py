"""``gates.sandbox``: which extra paths a gate may be given."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from spoolhq.services.projects.sandbox_settings import SandboxSettings


@pytest.fixture(autouse=True)
def user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path.resolve() / "user"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    monkeypatch.setenv("SPOOLHQ_HOME", str(folder / ".spoolhq"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    return folder


def message(**fields: list[str]) -> str:
    with pytest.raises(ValidationError) as raised:
        SandboxSettings.model_validate(fields)
    return str(raised.value)


def test_the_defaults_and_paths_that_are_accepted(user: Path) -> None:
    assert SandboxSettings().model_dump() == {
        "enabled": True,
        "network": [],
        "write_paths": [],
        "read_paths": [],
    }
    settings = SandboxSettings(
        network=["test"], write_paths=["~/.m2", str(user / "x")], read_paths=["~/.npmrc", "~/.ssh"]
    )
    assert settings.write_paths == ["~/.m2", str(user / "x")]


@pytest.mark.parametrize(
    ("path", "why"),
    [
        ("cache", "must be an absolute path or start with ~/, got 'cache'"),
        ("~other/x", "must be an absolute path or start with ~/, got '~other/x'"),
        ("~/", "must not be the home folder, got '~/'"),
        ("~/.spoolhq/logs", "'~/.spoolhq/logs' overlaps the SpoolHQ home"),
        ("~/.ssh", "'~/.ssh' overlaps ~/.ssh, which gates may not read"),
        ("~/.ssh/keys", "'~/.ssh/keys' overlaps ~/.ssh, which gates may not read"),
        ("~/.config", "'~/.config' overlaps ~/.config/gh, which gates may not read"),
        ("~/.mozilla", "'~/.mozilla' overlaps ~/.mozilla, which gates may not read"),
    ],
)
def test_a_refused_write_path_says_why(path: str, why: str) -> None:
    said = message(write_paths=[path])
    assert "write_paths" in said and why in said


def test_the_file_system_root_is_refused(user: Path) -> None:
    root = user.anchor  # "/", or the drive on Windows
    assert f"must not be the whole file system, got {root!r}" in message(write_paths=[root])
    assert f"{root!r} overlaps the SpoolHQ home" in message(read_paths=[root])


@pytest.mark.parametrize("path", ["~/.spoolhq", "~/.spoolhq/token", "~/"])
def test_read_paths_never_reach_the_spoolhq_home(path: str) -> None:
    said = message(read_paths=[path])
    assert "read_paths" in said and f"{path!r} overlaps the SpoolHQ home" in said


def test_a_write_path_that_links_to_a_denied_folder_is_refused(
    user: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(user / "claude"))
    assert "which gates may not read" in message(write_paths=["~/claude/projects"])


def test_only_the_four_offline_gates_can_be_given_the_network() -> None:
    assert "network" in message(network=["acceptance"])

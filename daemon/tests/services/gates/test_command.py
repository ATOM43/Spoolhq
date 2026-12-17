"""Splitting gate commands without a shell, and the gate environment."""

import shlex
import sys

import pytest

from spoolhq.services.gates import SHELL_SYNTAX_ERROR, exact_command, gate_env, split_command


@pytest.mark.parametrize(
    "command",
    [
        "just test && rm -rf /",
        "just test | tee x",
        "echo `id`",
        "just test || true",
        "just test; rm x",
        "just test > out",
        "just test < in",
        "echo $(id)",
    ],
)
def test_shell_syntax_is_refused(command: str) -> None:
    with pytest.raises(ValueError, match=SHELL_SYNTAX_ERROR):
        split_command(command)


def test_quoted_argument_with_spaces_is_one_argument() -> None:
    assert split_command('pytest -k "adds two numbers" tests') == [
        "pytest",
        "-k",
        "adds two numbers",
        "tests",
    ]


def test_unclosed_quote_is_refused() -> None:
    with pytest.raises(ValueError, match="can't be split into arguments: No closing quotation"):
        split_command('pytest -k "oops')


def test_gate_env_drops_secrets_and_adds_ci_settings() -> None:
    parent = {
        "PATH": "/usr/bin",
        "HOME": "/home/me",
        "ANTHROPIC_API_KEY": "sk",
        "GITHUB_TOKEN": "gh",
        "MY_SECRET": "s",
        "CLICKUP_API_KEY": "c",
        "DB_PASSWORD": "p",
        "LC_ALL": "C.UTF-8",
        "FORCE_COLOR": "1",
    }

    env = gate_env(parent, platform="linux")

    assert env == {
        "PATH": "/usr/bin",
        "HOME": "/home/me",
        "LC_ALL": "C.UTF-8",
        "CI": "1",
        "NO_COLOR": "1",
        "FORCE_COLOR": "0",
        "PY_COLORS": "0",
        "TZ": "UTC",
        "SPOOLHQ_IN_RUN": "1",
    }


def test_gate_env_keeps_windows_system_variables() -> None:
    env = gate_env({"SystemRoot": "C:\\Windows", "Path": "C:\\bin"}, platform="win32")
    assert env["SystemRoot"] == "C:\\Windows"
    assert env["Path"] == "C:\\bin"


def test_a_command_must_match_a_declared_one_token_for_token() -> None:
    assert exact_command("prettier --write .", {"format": "prettier --write ."}) == [
        "prettier",
        "--write",
        ".",
    ]
    for declared in ("prettier", "prettier --write", "prettier --write . --check"):
        refused = exact_command("prettier --write .", {"format": declared, "lint": None})
        assert isinstance(refused, str) and "is not one of the project's commands" in refused
    assert isinstance(exact_command("fmt && rm -rf /", {"format": "fmt"}), str)


# --- paths in a declared command, per platform ------------------------------------------

windows_only = pytest.mark.skipif(
    sys.platform != "win32", reason="a backslash is a path separator only on Windows"
)
posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="a backslash is an escape only on Linux and macOS"
)
PS1 = r".\scripts\fmt.ps1"


def test_plain_shlex_drops_the_backslashes_on_every_platform() -> None:
    assert shlex.split(PS1) == [".scriptsfmt.ps1"]  # why split_args exists


@windows_only
def test_a_windows_backslash_path_is_kept_and_matches_only_itself() -> None:
    assert split_command(PS1) == [PS1]
    command = rf"powershell -File {PS1} --root=src\app"
    argv = ["powershell", "-File", PS1, r"--root=src\app"]
    assert exact_command(command, {"format": command}) == argv
    for declared in (command.replace("\\", "/"), command.replace("\\", ""), "powershell"):
        assert isinstance(exact_command(command, {"format": declared}), str)


@windows_only
def test_a_windows_quoted_path_with_a_space_is_one_argument() -> None:
    command = r'"C:\My Tools\fmt.exe" --config="C:\My Tools\fmt.toml" .\src'
    argv = [r"C:\My Tools\fmt.exe", r"--config=C:\My Tools\fmt.toml", r".\src"]
    assert exact_command(command, {"format": command}) == argv


@posix_only
def test_a_posix_backslash_is_an_escape() -> None:
    assert split_command(r"./my\ tools/fmt --check") == ["./my tools/fmt", "--check"]


def test_a_forward_slash_path_splits_the_same_on_every_platform() -> None:
    command = './scripts/fmt.sh "./my src" --check'
    argv = ["./scripts/fmt.sh", "./my src", "--check"]
    assert exact_command(command, {"format": command}) == argv

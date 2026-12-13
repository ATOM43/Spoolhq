"""Gate commands: split without a shell, resolve the program, scrub the environment."""

import fnmatch
import os
import shlex
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from spoolhq.core.agent_policy import allowed_env

SHELL_SYNTAX = ("&&", "||", "|", ";", ">", "<", "`", "$(")
SHELL_SYNTAX_ERROR = "shell syntax isn't supported; put it in a justfile recipe"
# Never passed to a gate, even if the allowlist ever grows to match one.
SECRET_PATTERNS = ("ANTHROPIC_API_KEY", "*_TOKEN", "*_KEY", "*_SECRET", "*_PASSWORD")
GATE_ENV_SET = {
    "CI": "1",  # no watch modes or prompts
    "NO_COLOR": "1",
    "FORCE_COLOR": "0",
    "PY_COLORS": "0",
    "TZ": "UTC",
}


def split_args(command: str) -> list[str]:
    """``shlex.split``, except that on Windows a backslash is a path separator, not an
    escape. Not ``posix=False``: that keeps the quotes and splits ``--x="a b"`` in two."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=False)
    lexer.whitespace_split = True
    lexer.commenters = ""
    if sys.platform == "win32":
        lexer.escape = ""
    return list(lexer)


def split_command(command: str) -> list[str]:
    """``command`` as an argument list; ``ValueError`` for shell syntax or bad quoting."""
    if any(token in command for token in SHELL_SYNTAX):
        raise ValueError(SHELL_SYNTAX_ERROR)
    try:
        argv = split_args(command)
    except ValueError as exc:
        raise ValueError(f"can't be split into arguments: {exc}") from exc
    if not argv:
        raise ValueError("must not be empty")
    return argv


def check_gate_command(command: str) -> str:
    """Validator for ``project.yaml``'s ``commands.*``."""
    split_command(command)
    return command


def resolve_program(program: str, env: Mapping[str, str], cwd: Path) -> str | None:
    """The program's path, or ``None``: looked up on the scrubbed ``PATH``, or in ``cwd``,
    where the command runs, when it names a folder (``./scripts/fmt``)."""
    if os.path.dirname(program):
        program = str(cwd.absolute() / program)
    path = next((value for name, value in env.items() if name.upper() == "PATH"), None)
    return shutil.which(program, path=path)


def gate_env(parent: Mapping[str, str], *, platform: str) -> dict[str, str]:
    """The agent's environment allowlist, minus anything secret-looking, plus GATE_ENV_SET."""
    env = {
        name: value
        for name, value in allowed_env(parent, platform=platform).items()
        if not any(fnmatch.fnmatchcase(name.upper(), pattern) for pattern in SECRET_PATTERNS)
    }
    env.update(GATE_ENV_SET)
    return env


def command_refusal(
    argv: Sequence[str], allowed: Sequence[str], exact: Sequence[Sequence[str]] = ()
) -> str | None:
    """Why ``argv`` may not run, or ``None``: it must start with one of the commands
    the implementer may run (``just test`` allows ``just test -k x``), or equal one of
    ``exact`` token for token (a ticket's declared commands; a prefix of a model-written
    declaration could end at a launcher such as ``uv run`` and run anything)."""
    if any(list(argv) == list(command) for command in exact):
        return None
    for command in allowed:
        try:
            prefix = split_command(command)
        except ValueError:
            continue
        if list(argv[: len(prefix)]) == prefix:
            return None
    listed = ", ".join(
        [*(f"`{command}`" for command in allowed), *(f"exactly `{shlex.join(c)}`" for c in exact)]
    )
    return f"`{' '.join(argv)}` is not one of the project's commands ({listed or 'none'})"


def exact_command(requested: str, declared: Mapping[str, str | None]) -> list[str] | str:
    """``requested`` as an argument list if it equals one of ``declared``'s commands
    token for token (never a prefix, substring or first token), else why not."""
    try:
        argv = split_command(requested)
        exact = [split_command(command) for command in declared.values() if command]
    except ValueError as exc:
        return f"`{requested}` can't run: {exc}"
    return command_refusal(argv, (), exact) or argv

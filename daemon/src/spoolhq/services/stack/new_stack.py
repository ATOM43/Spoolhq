"""A stack that no template covers. The agent names languages and packages; the commands,
the programs and the setup ticket's fixed scope are SpoolHQ's own."""

import os
import re
import sys
from collections.abc import Collection
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from spoolhq.services.gates import gate_env
from spoolhq.services.gates.command import resolve_program
from spoolhq.services.projects import Commands

MAX_LINE = 300
MAX_DEPENDENCIES = 40
MAX_NAME = 214
Language = Literal["python", "node", "rust"]
MANIFEST_NAMES: dict[Language, str] = {
    "python": "pyproject.toml",
    "node": "package.json",
    "rust": "Cargo.toml",
}
LABELS: dict[Language, str] = {"python": "Python", "node": "Node", "rust": "Rust"}
_PROGRAMS: dict[Language, tuple[str, ...]] = {
    "python": ("uv",),
    "node": ("node", "pnpm"),
    "rust": ("cargo",),
}
_PACKAGE_NAMES: dict[Language, re.Pattern[str]] = {
    "python": re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"),
    "node": re.compile(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*"),
    "rust": re.compile(r"[A-Za-z][A-Za-z0-9_-]*"),
}
NEW_STACK_COMMANDS = Commands(
    install="just install",
    lint="just lint",
    test="just test",
    format="just format",
    format_check="just format-check",
    lock="just lock",
)


def one_line(value: str) -> str:
    value = value.strip()
    if not value or not all(char.isprintable() or char == "\u00a0" for char in value):
        raise ValueError("must be one non-empty line")
    if len(value) > MAX_LINE:
        raise ValueError(f"has {len(value)} characters, at most {MAX_LINE}")
    return value


Line = Annotated[str, AfterValidator(one_line)]


def package_key(language: Language, name: str) -> str:
    """``name`` as two spellings of one package compare: only Python has more than one."""
    return re.sub(r"[-_.]+", "-", name).lower() if language == "python" else name


class Packages(BaseModel):
    """Languages, and each one's direct dependencies by name."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    languages: tuple[Language, ...] = Field(min_length=1, max_length=len(LABELS))
    dependencies: dict[Language, tuple[str, ...]]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if len(set(self.languages)) != len(self.languages):
            raise ValueError("languages names one twice")
        if set(self.dependencies) != set(self.languages):
            raise ValueError("dependencies must have exactly the languages as keys")
        for language, names in self.dependencies.items():
            if len(names) > MAX_DEPENDENCIES:
                raise ValueError(
                    f"{language} has {len(names)} dependencies, at most {MAX_DEPENDENCIES}"
                )
            for name in names:
                if len(name) > MAX_NAME or not _PACKAGE_NAMES[language].fullmatch(name):
                    raise ValueError(f"{name[:80]!r} is not a {language} package name")
            if len({package_key(language, name) for name in names}) != len(names):
                raise ValueError(f"{language} names a dependency twice")
        return self

    def listed(self) -> list[str]:
        """``Python (pyproject.toml): typer, pytest``, one line per language."""
        return [
            f"{LABELS[language]} ({MANIFEST_NAMES[language]}): "
            + (", ".join(self.dependencies[language]) or "none")
            for language in self.languages
        ]

    def approves(self, language: Language, name: str) -> bool:
        names = self.dependencies.get(language, ())
        return package_key(language, name) in {package_key(language, n) for n in names}


class NewStack(Packages):
    """What the agent answers when no template fits (untrusted, but checked)."""

    summary: Line


def stack_programs(stack: NewStack) -> list[str]:
    return ["just", *(program for name in stack.languages for program in _PROGRAMS[name])]


def missing_programs(programs: Collection[str], folder: Path) -> list[str]:
    """Those of ``programs`` that the gates wouldn't find."""
    env = gate_env(os.environ, platform=sys.platform)
    return [program for program in programs if resolve_program(program, env, folder) is None]


def setup_scope(stack: NewStack) -> tuple[str, ...]:
    """The bullets SpoolHQ adds to the setup ticket's scope."""
    return (
        "Add a `justfile` with the recipes `install`, `lock`, `lint`, `format`, `format-check`"
        " and `test`",
        "`just lock` writes only lockfiles; `just install` installs from the lockfiles and"
        " changes no tracked file",
        "`just install` also downloads everything that `just lint` and `just test` need, a"
        " browser for browser tests included",
        "Browser tests run in `just test` only if they start and stop their own server",
        "Each manifest names exact versions, and only the approved dependencies: "
        + "; ".join(stack.listed()),
        "Add a `.gitignore` for the stack that doesn't ignore the lockfiles",
        "Add no lockfile, no CI workflow and no agent settings; SpoolHQ writes the lockfiles",
    )

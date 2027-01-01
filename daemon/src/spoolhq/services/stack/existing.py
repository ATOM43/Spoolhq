"""Existing code without a test command: which stack it is, and what its setup ticket adds.

Code finds both in the default branch's last commit. Nothing of the repository runs, and no
link is read. ``code_stack`` raises StackError with the reason when SpoolHQ can't do it.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from spoolhq.services.git import GitError, branch_sha, checked_out, run_git
from spoolhq.services.projects import Commands, Project
from spoolhq.services.projects.manifests import (
    as_table,
    declared_names,
    is_manifest,
    parse_manifest,
)
from spoolhq.services.stack.new_stack import LABELS, Language, NewStack, missing_programs

CANT_SET_UP = (
    "SpoolHQ can't set up tests for this project itself: {}. Set the test command in Settings"
)
SETUP_COMMANDS = ("install", "lint", "test", "lock")
"""The commands a setup ticket can add. None that formats: it would rewrite every file."""
MAX_DEPTH = 2
_SKIPPED = {
    *("node_modules", ".venv", "vendor", "target"),
    *("test", "tests", "example", "examples", "fixtures"),
}
_NODE_LOCKS = {"pnpm-lock.yaml": "pnpm", "package-lock.json": "npm", "yarn.lock": "yarn"}
_OTHER_LANGUAGES = {"go.mod", "pom.xml", "build.gradle", "build.gradle.kts", "Gemfile"}
"""With one of them a few ``.py`` files don't make a Python project."""


class CodeManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    path: str
    """Repo-relative; untrusted."""
    language: Language
    manager: str


class CodeStack(BaseModel):
    """What the code is built with, and what the setup ticket has to add."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    languages: tuple[Language, ...]
    manifests: tuple[CodeManifest, ...]
    """Empty for Python files without any."""
    needs_project: bool
    """It has Python and no ``pyproject.toml`` with a ``[project]`` table."""
    missing: tuple[str, ...]
    """Those of ``SETUP_COMMANDS`` that aren't set."""

    @property
    def summary(self) -> str:
        managers = {
            language: dict.fromkeys(m.manager for m in self.manifests if m.language == language)
            for language in self.languages
        }
        return ", ".join(f"{LABELS[k]} with {' and '.join(v) or 'uv'}" for k, v in managers.items())

    @property
    def programs(self) -> list[str]:
        used = {manifest.manager for manifest in self.manifests}
        used |= {"uv"} if "python" in self.languages else set()
        return ["just", *(["node"] if "node" in self.languages else []), *sorted(used)]


@dataclass(frozen=True)
class CodeFiles:
    """What one commit holds."""

    paths: tuple[str, ...]
    """Every regular file."""
    texts: dict[str, str]
    """The text of each manifest that counts, by path."""


class CannotSetUp(Exception):
    """Why not, in words that fit ``CANT_SET_UP``."""


def find_justfile(names: Iterable[str]) -> str | None:
    """The file that ``just`` takes in a folder with these ``names``."""
    return next((n for n in sorted(names) if n.lower() in ("justfile", ".justfile")), None)


def _counts(path: str, depth: int | None = MAX_DEPTH) -> bool:
    folders = path.split("/")[:-1]
    return not _SKIPPED & set(folders) and (depth is None or len(folders) <= depth)


@lru_cache(maxsize=16)
def read_code(repo: Path, commit: str) -> CodeFiles:
    entries = run_git(["ls-tree", "-r", "--full-tree", "-z", commit], repo).check().stdout
    split = [entry.partition("\t") for entry in entries.split("\0") if entry]
    paths = tuple(path for mode, _, path in split if mode.startswith("100"))  # no link
    texts = {
        path: run_git(["show", f"{commit}:{path}"], repo).check().stdout
        for path in paths
        if is_manifest(path) and _counts(path)
    }
    return CodeFiles(paths, texts)


def _folder(path: str) -> str:
    return path.rpartition("/")[0]


def _node_managers(paths: Iterable[str]) -> dict[str, str]:
    """Folder → the package manager whose lockfile is there."""
    found: dict[str, str] = {}
    for path in sorted(paths):
        name = path.rsplit("/", 1)[-1]
        if (manager := _NODE_LOCKS.get(name)) is None:
            continue
        if other := found.get(_folder(path)):
            first = next(lock for lock, tool in _NODE_LOCKS.items() if tool == other)
            where = f" in {_folder(path)}" if _folder(path) else ""
            raise CannotSetUp(f"{first} and {name} are both there{where}")
        found[_folder(path)] = manager
    return found


def _manager(path: str, managers: dict[str, str]) -> str:
    """By the nearest lockfile, in the folder of ``path`` or above it."""
    while path:
        path = _folder(path)
        if path in managers:
            return managers[path]
    return "npm"


def _check_python(texts: dict[str, str]) -> bool:
    """Whether a ``pyproject.toml`` has a ``[project]`` table."""
    found = False
    for path, text in texts.items():
        if not path.endswith("pyproject.toml"):
            continue
        data = parse_manifest("pyproject.toml", text)
        if "project" in data:
            found = True
        elif "poetry" in as_table(data.get("tool")):
            raise CannotSetUp("it uses Poetry")
    return found


def find_stack(files: CodeFiles, commands: Commands) -> CodeStack:
    """Raises CannotSetUp."""
    near = [path for path in files.paths if _counts(path)]
    names = {path.rsplit("/", 1)[-1] for path in near}
    if "poetry.lock" in names:
        raise CannotSetUp("it uses Poetry")
    managers = _node_managers(near)
    manifests: list[CodeManifest] = []
    for path, text in files.texts.items():
        try:
            declared_names(path.rsplit("/", 1)[-1], text)
        except (ValueError, AttributeError, RecursionError):
            raise CannotSetUp(f"{path} can't be read") from None
        if path.endswith("package.json"):
            manager = _manager(path, managers)
            manifests.append(CodeManifest(path=path, language="node", manager=manager))
        elif path.endswith("Cargo.toml"):
            manifests.append(CodeManifest(path=path, language="rust", manager="cargo"))
        else:
            manifests.append(CodeManifest(path=path, language="python", manager="uv"))
    has_project = _check_python(files.texts)
    found = {manifest.language for manifest in manifests}
    if not found and not names & _OTHER_LANGUAGES:
        found |= {"python" for p in files.paths if p.endswith(".py") and _counts(p, None)}
    if not found:
        raise CannotSetUp("it has no Python, Node or Rust code that SpoolHQ finds")
    return CodeStack(
        languages=tuple(language for language in LABELS if language in found),
        manifests=tuple(manifests),
        needs_project="python" in found and not has_project,
        missing=tuple(name for name in SETUP_COMMANDS if not getattr(commands, name)),
    )


def read_branch(settings: Project) -> CodeFiles:
    """The code that the tickets start from. Raises CannotSetUp."""
    repo, branch = settings.repo_path, settings.default_branch
    try:
        if run_git(["rev-parse", "--show-prefix"], repo).check().stdout.strip():
            raise CannotSetUp("it is a folder inside another repository")
        commit = branch_sha(repo, branch)
        if commit is None or not checked_out(repo, branch):
            raise CannotSetUp(f"its branch {branch} isn't checked out")
        return read_code(repo, commit)
    except GitError:
        raise CannotSetUp("git can't read it") from None


def declared(files: CodeFiles, code: CodeStack) -> dict[Language, set[str]]:
    """The packages that each language's manifests declare."""
    found: dict[Language, set[str]] = {language: set() for language in code.languages}
    for manifest in code.manifests:
        names = declared_names(manifest.path.rsplit("/", 1)[-1], files.texts[manifest.path])
        found[manifest.language] |= names
    return found


def missing_error(programs: Collection[str], folder: Path) -> str | None:
    """Why the stack can't be set up on this computer."""
    missing = missing_programs(programs, folder)
    if not missing:
        return None
    are = "which isn't" if len(missing) == 1 else "which aren't"
    return f"This stack needs {' and '.join(missing)}, {are} installed"


def code_scope(stack: NewStack, code: CodeStack) -> tuple[str, ...]:
    """The bullets SpoolHQ adds to the setup ticket's scope in existing code."""

    def listed(names: Iterable[str]) -> str:
        return ", ".join(f"`{name}`" for name in names)

    own = [name for name in SETUP_COMMANDS if name not in code.missing]
    lines = [
        f"Add the recipes {listed(code.missing)} to the justfile that is there, which keeps its"
        " name, or to a new `justfile`"
    ]
    if own:
        lines.append(f"Add no recipe for {listed(own)}: the project has a command for it already")
    if "lock" in code.missing:
        lines.append("`just lock` writes only lockfiles")
    if "install" in code.missing:
        lines.append(
            "`just install` installs from the lockfiles, changes no tracked file, and also"
            " downloads everything that lint and the tests need"
        )
    lines.append(f"The package managers stay: {code.summary}")
    if any(stack.dependencies.values()):
        lines.append(
            "Add only these packages, each with one exact version, as development dependencies to"
            " the manifest that is there: " + "; ".join(stack.listed())
        )
    lines.append("Every other package and package setting stays exactly as it is")
    if code.needs_project:
        lines.append(
            "Add a `[project]` table in a `pyproject.toml`, beside the `requirements*.txt` if"
            " there is one, with the packages of those files exactly as they stand there; the"
            " files themselves stay"
        )
    return (
        *lines,
        "Change no product code and no existing test",
        "Switch a linter rule that the code doesn't pass off in the linter's settings, each with"
        " a comment that says how many places it concerns",
        "Leave a test that fails before any change out by its name in the test runner's settings,"
        " each with a comment; all others run",
        "At least one test runs; if there is none, add one that imports or starts a part of the"
        " product",
        "`.gitignore` ignores what the tools install and write, but no lockfile",
        "Add no lockfile, no CI workflow and no agent settings; SpoolHQ writes the lockfiles",
    )

"""The rules of a new stack's setup ticket, which builds the skeleton in an empty repository.

Which ticket that is comes only from ``.spoolhq/setup.json``, written when the plan was
approved, and only until the ticket is merged; nothing in a ticket's text counts. The plan
approved a list of dependencies: ``setup_plan`` reads what the worktree declares and says
which of it that covers. It reads more than ``dependencies.py`` does for other tickets,
since the manifests' ``protected_paths`` pause, where a person would see the rest, doesn't
count for them here (``exempt_paths``). See ``docs/run-loop.md#the-setup-ticket``.
"""

import hashlib
import json
import tomllib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from spoolhq.services.git import ChangedFile, run_git, tag_exists
from spoolhq.services.projects import LOCKFILES, ProjectError
from spoolhq.services.projects.yaml_io import parse
from spoolhq.services.runloop.dependencies import (
    Change,
    ChangeKey,
    Tree,
    as_table,
    change_key,
    declared_specs,
    is_manifest,
    is_pinned,
    judged,
    local_folder,
    outside_sources,
    requirement_specs,
    table_specs,
)
from spoolhq.services.runloop.lock_text import SETTINGS
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.policy import path_matches
from spoolhq.services.scheduler.create import TAG_PREFIX
from spoolhq.services.stack import Language, Setup, read_setup

JUSTFILE = "justfile"
PLAN = "plan"
"""Who approved, in a lock record and in the merge policy's ``waived``."""
_EXEMPT = (
    JUSTFILE,
    "**/pyproject.toml",
    "**/package.json",
    "**/Cargo.toml",
    *(f"**/{name}" for name in LOCKFILES),
)
_SETTINGS_FILES = (
    "**/.npmrc",
    "**/uv.toml",
    "**/.cargo/config*",
    "**/.pnpmfile.*",
    "**/pnpm-workspace.yaml",
)
_VENDORED = {"node_modules", ".venv", "target"}
_NPM_SETTINGS = ("overrides", "resolutions", "pnpm")
_CARGO_SETTINGS = ("patch", "replace")
_CARGO_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")
_CARGO_KEYS = {"features", "default-features", "optional"}
# The [tool.uv] keys that can't change where a package comes from or which one it is.
_UV_KEYS = {
    "build-backend",
    "default-groups",
    "environments",
    "managed",
    "package",
    "required-version",
    "workspace",
}


def setup_of(ctx: RunContext) -> Setup | None:
    """The approved setup while the run's ticket is the one that does it."""
    setup = read_setup(ctx.workspace)
    if setup is None or setup.ticket != ctx.ticket_id:
        return None
    merged = tag_exists(ctx.project.repo_path, f"{TAG_PREFIX}{ctx.ticket_id}")
    return None if merged else setup


@dataclass
class SetupPlan:
    """What the worktree declares, against what the plan approved."""

    manifests: list[str] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    """Every declared dependency, and each file with ``SETTINGS``."""
    approved: set[ChangeKey] = field(default_factory=set)
    """The dependencies the plan approves; none while there are ``SETTINGS``."""
    unreadable: list[str] = field(default_factory=list)
    """Manifests whose dependencies can't be read."""


def _files(worktree: Path) -> list[str]:
    """Every file, also an ignored one: the lock command reads those too."""
    tracked = run_git(["ls-files", "-z"], worktree).check().stdout.split("\0")
    others = run_git(["ls-files", "--others", "-z"], worktree).check().stdout.split("\0")
    others = [path for path in others if not _VENDORED & set(path.split("/"))]
    return sorted({path for path in (*tracked, *others) if path})


def _change(path: str, name: str, after: str) -> Change:
    return {"manifest": path, "name": name, "before": None, "after": after}


def settings_change(path: str, value: object) -> Change:
    """Its hash is part of what a person approves, so a later edit asks again."""
    text = value if isinstance(value, bytes) else json.dumps(value, default=str).encode()
    return _change(path, SETTINGS, hashlib.sha256(text).hexdigest()[:7])


def more_specs(name: str, text: str) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    """The dependencies ``declared_specs`` leaves out, and the settings. Raises ValueError
    for a manifest that can't be read."""
    if name == "package.json":
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        extra = table_specs(data.get("optionalDependencies"), data.get("peerDependencies"))
        return extra, {key: data[key] for key in _NPM_SETTINGS if data.get(key)}
    if name.endswith(".txt"):
        lines = [line.split("#", 1)[0].strip() for line in text.splitlines()]
        other = [line for line in lines if line and not requirement_specs([line])]
        return [], {"lines": other} if other else {}
    data = tomllib.loads(text)
    if name == "Cargo.toml":
        targets = [as_table(target) for target in as_table(data.get("target")).values()]
        extra = table_specs(*(target.get(key) for target in targets for key in _CARGO_TABLES))
        return extra, {key: data[key] for key in _CARGO_SETTINGS if data.get(key)}
    uv = as_table(as_table(data.get("tool")).get("uv"))
    requires = as_table(data.get("build-system")).get("requires")
    return requirement_specs(requires), {k: v for k, v in uv.items() if k not in _UV_KEYS}


def is_settings_path(path: str) -> bool:
    return any(path_matches(pattern, path) for pattern in _SETTINGS_FILES)


def _is_settings_file(worktree: Path, path: str) -> bool:
    if not is_settings_path(path):
        return False
    try:
        return not only_lists_folders(path, (worktree / path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return True


def only_lists_folders(path: str, text: str) -> bool:
    """A ``pnpm-workspace.yaml`` with nothing but the workspace's folders changes no package."""
    if not path.endswith("pnpm-workspace.yaml"):
        return False
    try:
        found = parse(text)
    except ProjectError:
        return False
    return isinstance(found, dict) and set(found) == {"packages"}


def _language(path: str) -> Language:
    if path.endswith("package.json"):
        return "node"
    return "rust" if path.endswith("Cargo.toml") else "python"


def _plain(tree: Tree, change: Change) -> bool:
    """One exact registry version; a Cargo table may add only ``_CARGO_KEYS``."""
    manifest, after = judged(tree, change["manifest"], change["name"], change["after"] or "")
    if not is_pinned(manifest, after):
        return False
    _, brace, rest = after.partition(" {")
    return manifest.rsplit("/", 1)[-1] != "Cargo.toml" or not (
        brace and set(json.loads("{" + rest)) - _CARGO_KEYS
    )


def _read(worktree: Path, path: str) -> bytes:
    file = worktree / path
    return file.read_bytes() if file.is_file() and not file.is_symlink() else b""


def _declared(tree: Tree, path: str) -> Iterator[Change]:
    worktree = tree.worktree
    if (worktree / path).is_symlink():
        raise ValueError("a link")  # never read as a manifest without dependencies
    name, text = path.rsplit("/", 1)[-1], _read(worktree, path).decode()
    more, settings = more_specs(name, text)
    for dep, spec in (*declared_specs(name, text), *more):
        change, folder = _change(path, dep, spec), local_folder(tree, path, dep, spec)
        yield change if folder is None else {**change, "local": folder or "."}
    if "sources" in settings:  # a package of this repository comes from nowhere else
        outside = outside_sources(tree, path, settings.pop("sources"))
        settings |= {"sources": outside} if outside else {}
    if settings:
        yield settings_change(path, settings)


def setup_plan(ctx: RunContext) -> SetupPlan | None:
    """None unless the run's ticket is the setup ticket. Read again at every step: an
    attempt after the approval may add a file that takes it back."""
    setup = setup_of(ctx)
    if setup is None:
        return None
    root, plan = ctx.worktree.path, SetupPlan()
    tree = Tree(root)
    for path in _files(root):
        if not (root / path).exists():
            continue
        if _is_settings_file(root, path):
            plan.changes.append(settings_change(path, _read(root, path)))
        if not is_manifest(path):
            continue
        plan.manifests.append(path)
        try:
            plan.changes += _declared(tree, path)
        except (ValueError, AttributeError):
            plan.unreadable.append(path)
    if all(change["name"] != SETTINGS for change in plan.changes):
        plan.approved = {
            change_key(change)
            for change in plan.changes
            if setup.approves(_language(change["manifest"]), change["name"])
            and _plain(tree, change)
        }
    return plan


def exempt_paths(ctx: RunContext, main: str, changes: Iterable[ChangedFile]) -> list[str]:
    """The setup ticket's protected paths that need no person: a justfile, manifests and
    lockfiles that ``main`` doesn't have, unless another protected pattern matches too."""
    if setup_of(ctx) is None:
        return []
    policy = ctx.project.merge_policy
    others = [pattern for pattern in policy.protected_paths if pattern not in _EXEMPT]
    others += policy.protected_paths_extra
    listed = run_git(["ls-tree", "-r", "-z", "--name-only", main], ctx.worktree.path)
    there = set(listed.check().stdout.split("\0"))

    def matches(patterns: Sequence[str], path: str) -> bool:
        return any(path_matches(pattern, path) for pattern in patterns)

    return [
        change.path
        for change in changes
        if change.path not in there
        and matches(_EXEMPT, change.path)
        and matches(policy.protected_paths, change.path)
        and not matches(others, change.path)
    ]

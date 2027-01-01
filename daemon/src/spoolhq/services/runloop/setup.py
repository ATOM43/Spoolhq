"""The rules of a setup ticket: of a new stack, which builds the skeleton in an empty
repository, or of existing code, which gets its install, lint and test.

Which ticket that is comes only from ``.spoolhq/setup.json``, written when the plan was
approved, and only until the ticket is merged; nothing in a ticket's text counts. The plan
approved a list of dependencies: ``setup_plan`` reads what the worktree declares and says
which of it that covers. It reads more than ``dependencies.py`` does for other tickets,
since the manifests' ``protected_paths`` pause, where a person would see the rest, doesn't
count for them here (``exempt_paths``). In existing code only what differs from the default
branch counts (``_since``). See ``docs/run-loop.md#the-setup-ticket``.
"""

import hashlib
import json
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from spoolhq.services.git import ChangedFile, run_git, ticket_tags
from spoolhq.services.projects import LOCKFILES, ProjectError
from spoolhq.services.projects.manifests import (
    declared_specs,
    is_manifest,
    more_specs,
)
from spoolhq.services.projects.yaml_io import parse
from spoolhq.services.runloop.dependencies import (
    Change,
    ChangeKey,
    Tree,
    change_key,
    is_pinned,
    judged,
    local_folder,
    outside_sources,
)
from spoolhq.services.runloop.guards import merge_base
from spoolhq.services.runloop.lock_text import SETTINGS
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.runloop.policy import path_matches
from spoolhq.services.stack import Language, Setup, confirmed_setup

JUSTFILE = "justfile"
REMOVED = "removed"
"""What a change of ``SETTINGS`` that are gone says instead of their hash."""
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
_CARGO_KEYS = {"features", "default-features", "optional"}


def setup_of(ctx: RunContext) -> Setup | None:
    """The approved setup while the run's ticket is the one that does it."""
    setup = confirmed_setup(ctx.workspace)
    if setup is None or setup.ticket != ctx.ticket_id:
        return None
    merged = ctx.ticket_id in ticket_tags(ctx.project.repo_path).all
    return None if merged else setup


@dataclass
class SetupPlan:
    """What the worktree declares, against what the plan approved."""

    existing: bool = False
    """The code was there before; then ``changes`` are only what differs from main."""
    manifests: list[str] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    """Every declared dependency, and each file with ``SETTINGS``."""
    approved: set[ChangeKey] = field(default_factory=set)
    """The dependencies the plan approves; none while there are ``SETTINGS``."""
    unreadable: list[str] = field(default_factory=list)
    """Manifests whose dependencies can't be read."""


def _names(worktree: Path, *args: str) -> set[str]:
    """The paths that a git command with ``-z`` lists."""
    return set(filter(None, run_git(args, worktree).check().stdout.split("\0")))


def _files(worktree: Path) -> list[str]:
    """Every file, also an ignored one: the lock command reads those too."""
    others = _names(worktree, "ls-files", "--others", "-z")
    others = {path for path in others if not _VENDORED & set(path.split("/"))}
    return sorted(_names(worktree, "ls-files", "-z") | others)


def _change(path: str, name: str, after: str) -> Change:
    return {"manifest": path, "name": name, "before": None, "after": after}


def settings_change(path: str, value: object) -> Change:
    """Its hash is part of what a person approves, so a later edit asks again."""
    text = value if isinstance(value, bytes) else json.dumps(value, default=str).encode()
    return _change(path, SETTINGS, hashlib.sha256(text).hexdigest()[:7])


def is_settings_path(path: str) -> bool:
    return any(path_matches(pattern, path) for pattern in _SETTINGS_FILES)


def only_lists_folders(path: str, text: str | bytes) -> bool:
    """A ``pnpm-workspace.yaml`` with nothing but the workspace's folders changes no package."""
    if not path.endswith("pnpm-workspace.yaml"):
        return False
    try:
        found = parse(text if isinstance(text, str) else text.decode())
    except (ProjectError, UnicodeDecodeError):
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


def _on_disk(root: Path) -> Callable[[str], bytes | None]:
    """What the lock command would read at a path; None for a link."""

    def read(path: str) -> bytes | None:
        file = root / path
        if file.is_symlink():
            return None
        return file.read_bytes() if file.is_file() else b""

    return read


def _declared(tree: Tree, path: str, data: bytes | None) -> Iterator[Change]:
    if data is None:
        raise ValueError("a link")  # never read as a manifest without dependencies
    name, text = path.rsplit("/", 1)[-1], data.decode()
    more, settings = more_specs(name, text)
    for dep, spec in (*declared_specs(name, text), *more):
        change, folder = _change(path, dep, spec), local_folder(tree, path, dep, spec)
        yield change if folder is None else {**change, "local": folder or "."}
    if "sources" in settings:  # a package of this repository comes from nowhere else
        outside = outside_sources(tree, path, settings.pop("sources"))
        settings |= {"sources": outside} if outside else {}
    if settings:
        yield settings_change(path, settings)


def _found(
    tree: Tree, paths: Iterable[str], read: Callable[[str], bytes | None]
) -> tuple[list[Change], list[str]]:
    """What the files at ``paths`` declare, and the manifests that can't be read."""
    changes: list[Change] = []
    unreadable: list[str] = []
    for path in paths:
        data = read(path)
        if is_settings_path(path) and not only_lists_folders(path, data or b""):
            changes.append(settings_change(path, data or b""))
        if is_manifest(path):
            try:
                changes += _declared(tree, path, data)
            except (ValueError, AttributeError):
                unreadable.append(path)
    return changes, unreadable


def _moved(was: Tree, path: str) -> set[tuple[str, str]]:
    """The requirements beside a ``pyproject.toml`` that gets its first ``[project]`` table:
    listing one there, as it is written, adds nothing."""
    folder, _, name = path.rpartition("/")
    if name != "pyproject.toml" or "project" in was.data(path):
        return set()
    beside = [p for p in was.files if p.endswith(".txt") and p.rpartition("/")[0] == folder]
    texts = {p.rsplit("/", 1)[-1]: was.read(p) for p in beside if is_manifest(p)}
    return {spec for name, text in texts.items() for spec in declared_specs(name, text)}


def _since(was: Tree, before: list[Change], now: list[Change]) -> list[Change]:
    """What ``now`` has and ``before`` didn't, each with what it was, then what is gone. What is
    declared twice counts twice."""
    gone, fresh = list(before), list[Change]()
    moved = {path: _moved(was, path) for path in {change["manifest"] for change in now}}
    taken: set[tuple[str, str, str]] = set()
    for change in now:
        path, spec = change["manifest"], (change["name"], change["after"])
        if change in gone:
            gone.remove(change)
        elif spec in moved[path]:
            taken.add((path.rpartition("/")[0], *spec))
        else:
            fresh.append(change)
    found = []
    for change in fresh:
        same = (c for c in gone if all(c[key] == change[key] for key in ("manifest", "name")))
        if old := next(same, None):
            gone.remove(old)
            change = {**change, "before": old["after"]}
        found.append(change)
    for old in gone:
        path, name, spec = old["manifest"], old["name"], old["after"]
        if path.endswith(".txt") and (path.rpartition("/")[0], name, spec) in taken:
            continue
        # Without its settings a package can come from another place, so a person is asked first.
        left = REMOVED if name == SETTINGS else None
        found.append({**old, "before": spec, "after": left})
    return found


def setup_plan(ctx: RunContext) -> SetupPlan | None:
    """None unless the run's ticket is the setup ticket. Read again at every step: an
    attempt after the approval may add a file that takes it back."""
    setup = setup_of(ctx)
    if setup is None:
        return None
    root = ctx.worktree.path
    tree, paths = Tree(root), [path for path in _files(root) if (root / path).exists()]
    plan = SetupPlan(setup.existing, [path for path in paths if is_manifest(path)])
    if not setup.existing:
        plan.changes, plan.unreadable = _found(tree, paths, _on_disk(root))
    else:
        was = Tree(root, merge_base(ctx))
        there = _names(root, "ls-tree", "-r", "--full-tree", "--name-only", "-z", was.rev)
        differ = _names(root, "diff", "--name-only", "--no-renames", "-z", was.rev)
        before, _ = _found(was, sorted(differ & was.files), lambda path: was.read(path).encode())
        paths = [path for path in paths if path in differ or path not in there]
        now, plan.unreadable = _found(tree, paths, _on_disk(root))
        plan.changes = _since(was, before, now)
    if all(change["name"] != SETTINGS for change in plan.changes):
        plan.approved = {
            change_key(change)
            for change in plan.changes
            if change["before"] is None
            and setup.approves(_language(change["manifest"]), change["name"])
            and _plain(tree, change)
        }
    return plan


def exempt_paths(
    ctx: RunContext, main: str, changes: Iterable[ChangedFile], waiting: Collection[str]
) -> list[str]:
    """The setup ticket's protected paths that need no person: a justfile, manifests and
    lockfiles, unless another protected pattern matches too. A new stack's only when ``main``
    doesn't have them; in existing code all but the manifests in ``waiting``, which hold
    something that nobody approved."""
    setup = setup_of(ctx)
    if setup is None:
        return []
    policy = ctx.project.merge_policy
    others = [pattern for pattern in policy.protected_paths if pattern not in _EXEMPT]
    others += policy.protected_paths_extra
    asked = set(waiting)
    if not setup.existing:
        asked = _names(ctx.worktree.path, "ls-tree", "-r", "-z", "--name-only", main)

    def matches(patterns: Sequence[str], path: str) -> bool:
        return any(path_matches(pattern, path) for pattern in patterns)

    return [
        change.path
        for change in changes
        if change.path not in asked
        and matches(_EXEMPT, change.path)
        and matches(policy.protected_paths, change.path)
        and not matches(others, change.path)
    ]

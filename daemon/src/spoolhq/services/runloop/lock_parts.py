"""What a lockfile records from a manifest besides the dependencies (T131).

A changed package version, workspace member or ``requires-python`` outdates the lockfile,
and a ``--locked`` command then fails, although no dependency changed. ``changed_parts``
names such changes, so that ``lock_dependencies`` runs ``commands.lock`` for them without
asking anyone. Locking resolves packages, though, so everything else that could make it
fetch another one, which ``dependency_changes`` leaves out, is in ``unseen_changes`` and
needs approval first. Manifests are untrusted: a value of the wrong type is just another
value. See ``docs/run-loop.md#dependencies``.
"""

import json
from pathlib import Path
from typing import Any

from spoolhq.services.git import run_git
from spoolhq.services.projects.manifests import as_table, more_specs
from spoolhq.services.runloop.dependencies import (
    Change,
    Tree,
    changed_manifests,
    outside_sources,
)
from spoolhq.services.runloop.setup import (
    is_settings_path,
    only_lists_folders,
    settings_change,
)


def _parts(path: str, data: dict[str, Any]) -> dict[str, Any]:
    """The parts of a manifest that its lockfile records, by the name a person knows."""
    name = path.rsplit("/", 1)[-1]
    if name == "package.json":
        kinds = ("dependencies", "devDependencies")
        return {
            "name": data.get("name"),
            "version": data.get("version"),
            "workspaces": data.get("workspaces"),
            "dependency groups": [sorted(as_table(data.get(kind))) for kind in kinds],
        }
    if name == "Cargo.toml":
        package, workspace = as_table(data.get("package")), as_table(data.get("workspace"))
        return {
            "name": package.get("name"),
            "version": package.get("version"),
            "workspace": [
                package.get("workspace"),
                "workspace" in data,
                workspace.get("members"),
                workspace.get("exclude"),
                as_table(workspace.get("package")).get("version"),
            ],
            "features": data.get("features"),
        }
    if name != "pyproject.toml":
        return {}
    project, uv = as_table(data.get("project")), as_table(as_table(data.get("tool")).get("uv"))
    return {
        "name": project.get("name"),
        "version": project.get("version"),
        "requires-python": project.get("requires-python"),
        "workspace": uv.get("workspace"),
        "optional groups": [project.get("optional-dependencies"), data.get("dependency-groups")],
    }


def changed_parts(worktree: Path, base: str, head: str = "HEAD") -> list[str]:
    """``version in Cargo.toml`` for each part that changed between ``base`` and ``head``. A
    new or deleted manifest changes all it has."""
    old, new = Tree(worktree, base), Tree(worktree, head)
    found: list[str] = []
    for path in changed_manifests(worktree, base, head):
        before, after = _parts(path, old.data(path)), _parts(path, new.data(path))
        found += [f"{part} in {path}" for part, value in after.items() if value != before[part]]
    return found


def _unseen(tree: Tree, path: str) -> tuple[dict[str, str], dict[str, Any]]:
    """The dependencies and the package settings of a manifest that ``dependency_changes``
    doesn't look at."""
    try:
        specs, settings = more_specs(path.rsplit("/", 1)[-1], tree.read(path) or "{}")
    except (ValueError, AttributeError, RecursionError):
        return {}, {}  # locking fails on it, and says so
    if outside := outside_sources(tree, path, settings.pop("sources", None)):
        settings["sources"] = outside
    return dict(specs), settings


def unseen_changes(worktree: Path, base: str, head: str = "HEAD") -> list[Change]:
    """Changes since ``base`` that ``dependency_changes`` leaves out and that decide which
    package is fetched or from where: optional, peer, target and build dependencies, and the
    package managers' settings, in a manifest or in a file of their own."""
    old, new = Tree(worktree, base), Tree(worktree, head)
    found: list[Change] = []
    for path in changed_manifests(worktree, base, head):
        (before, was), (after, now) = _unseen(old, path), _unseen(new, path)
        found += [
            {"manifest": path, "name": name, "before": before.get(name), "after": after.get(name)}
            for name in sorted(before.keys() | after.keys())
            if before.get(name) != after.get(name)
        ]
        if json.dumps(was, sort_keys=True, default=str) != json.dumps(
            now, sort_keys=True, default=str
        ):
            found.append(settings_change(path, now))
    diff = run_git(("diff", "--name-only", "--no-renames", "-z", base, head), worktree)
    for path in filter(is_settings_path, diff.check().stdout.split("\0")):
        text = new.read(path)
        if not only_lists_folders(path, text):
            found.append(settings_change(path, text.encode()))
    return found

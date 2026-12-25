"""Dependencies in manifests: the names a ticket adds, for the merge policy, and every
dependency it adds, removes or changes, for locking (T97).

Manifests are read with the standard library: ``pyproject.toml`` (project, optional
and group dependencies), ``package.json`` (``dependencies``, ``devDependencies``),
``Cargo.toml`` (``[dependencies]``, dev, build and workspace ones) and
``requirements*.txt``. A manifest that doesn't parse has no dependencies.
"""

import json
import re
import tomllib
from collections.abc import Iterable
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from spoolhq.services.git import ChangedFile, run_git
from spoolhq.services.projects import MANIFESTS

_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:[\[<>=!~;@ ]|$)")
_SEMVER = r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
_PINNED_NPM = re.compile(_SEMVER)
_PINNED_CARGO = re.compile(r"=\s*" + _SEMVER)
# name[extras] == version [; marker]: one exact version, no wildcard, no second clause.
_PINNED_PYTHON = re.compile(
    r"\s*[A-Za-z0-9][A-Za-z0-9._-]*\s*(?:\[[^\]]*\])?\s*===?\s*[A-Za-z0-9][A-Za-z0-9.+!_-]*\s*(?:;.*)?"
)


Change = dict[str, Any]
"""``manifest``, ``name``, ``before`` and ``after`` (a spec, ``None`` when absent)."""
ChangeKey = tuple[str, str, str | None]


def change_key(change: Change) -> ChangeKey:
    return change["manifest"], change["name"], change["after"]


def is_manifest(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatchcase(name, pattern) for pattern in MANIFESTS)


def _python_name(requirement: Any) -> str | None:
    match = _REQUIREMENT.match(requirement) if isinstance(requirement, str) else None
    return re.sub(r"[-_.]+", "-", match.group(1)).lower() if match else None


def table_specs(*tables: Any) -> list[tuple[str, str]]:
    """Each key and its spec: a string as it is; a Cargo table as its ``version``, then the
    rest of the table as JSON (no version: all of it as JSON)."""
    found: list[tuple[str, str]] = []
    for table in tables:
        for key, value in (table if isinstance(table, dict) else {}).items():
            if isinstance(value, dict) and isinstance(value.get("version"), str):
                rest = {k: v for k, v in value.items() if k != "version"}
                value = value["version"] + (f" {json.dumps(rest, sort_keys=True)}" if rest else "")
            spec = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
            found.append((key, spec))
    return found


def requirement_specs(*lists: Any) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for items in lists:
        for item in items if isinstance(items, list) else ():
            if name := _python_name(item):
                found.append((name, item.strip()))
    return found


def declared_specs(name: str, text: str) -> list[tuple[str, str]]:
    """Each dependency declared in the manifest file ``name`` (its base name), with its
    version spec as written (a requirement string for Python); one declared in two tables
    is there twice."""
    try:
        if name == "package.json":
            data = json.loads(text)
            return table_specs(data.get("dependencies"), data.get("devDependencies"))
        if name.endswith(".txt"):
            lines = (line.split("#", 1)[0] for line in text.splitlines())
            return requirement_specs([ln for ln in lines if not ln.lstrip().startswith("-")])
        data = tomllib.loads(text)
    except (ValueError, AttributeError):
        return []
    if name == "Cargo.toml":
        workspace = data.get("workspace")
        return table_specs(
            data.get("dependencies"),
            data.get("dev-dependencies"),
            data.get("build-dependencies"),
            workspace.get("dependencies") if isinstance(workspace, dict) else None,
        )
    project = data.get("project")
    project = project if isinstance(project, dict) else {}
    optional = project.get("optional-dependencies")
    groups = data.get("dependency-groups")
    return requirement_specs(
        project.get("dependencies"),
        *(optional.values() if isinstance(optional, dict) else ()),
        *(groups.values() if isinstance(groups, dict) else ()),
    )


def manifest_specs(name: str, text: str) -> dict[str, str]:
    """``declared_specs`` by name, the last one of a name."""
    return dict(declared_specs(name, text))


def manifest_names(name: str, text: str) -> set[str]:
    """The dependency names declared in the manifest file ``name`` (its base name)."""
    return set(manifest_specs(name, text))


def is_pinned(manifest: str, spec: str) -> bool:
    """Whether ``spec`` names one exact version: ``1.2.3`` in ``package.json``, ``=1.2.3``
    in ``Cargo.toml``, ``name==1.2.3`` for Python. A range, a tag, a path or a git source
    is not."""
    name = manifest.rsplit("/", 1)[-1]
    if name == "package.json":
        return _PINNED_NPM.fullmatch(spec) is not None
    if name == "Cargo.toml":
        return _PINNED_CARGO.fullmatch(spec.split(" {", 1)[0]) is not None
    return "*" not in spec and _PINNED_PYTHON.fullmatch(spec) is not None


def _show(worktree: Path, revision: str) -> str:
    shown = run_git(("show", revision), worktree)
    return shown.stdout if shown.returncode == 0 else ""


def added_dependencies(worktree: Path, base: str, changes: Iterable[ChangedFile]) -> list[str]:
    """The names the staged index adds to a manifest against ``base``, sorted."""
    added: set[str] = set()
    for change in changes:
        name = change.path.rsplit("/", 1)[-1]
        if not is_manifest(name):
            continue
        before = manifest_names(name, _show(worktree, f"{base}:{change.old_path or change.path}"))
        added |= manifest_names(name, _show(worktree, f":{change.path}")) - before
    return sorted(added)


def dependency_changes(worktree: Path, base: str, head: str = "HEAD") -> list[Change]:
    """Every dependency the manifests change between ``base`` and ``head``: ``manifest``,
    ``name``, ``before`` and ``after`` (a spec, ``None`` when absent), sorted. A renamed
    manifest counts as removed and added."""
    listed = run_git(("diff", "--name-only", "--no-renames", "-z", base, head), worktree)
    found: list[Change] = []
    for path in sorted(p for p in listed.check().stdout.split("\0") if p and is_manifest(p)):
        name = path.rsplit("/", 1)[-1]
        before = manifest_specs(name, _show(worktree, f"{base}:{path}"))
        after = manifest_specs(name, _show(worktree, f"{head}:{path}"))
        for dep in sorted(before.keys() | after.keys()):
            if before.get(dep) != after.get(dep):
                was, now = before.get(dep), after.get(dep)
                found.append({"manifest": path, "name": dep, "before": was, "after": now})
    return found

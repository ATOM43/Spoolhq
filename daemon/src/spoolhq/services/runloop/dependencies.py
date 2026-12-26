"""Dependencies in manifests: the names a ticket adds, for the merge policy, and every
dependency it adds, removes or changes, for locking (T97).

Manifests are read with the standard library: ``pyproject.toml`` (project, optional
and group dependencies), ``package.json`` (``dependencies``, ``devDependencies``),
``Cargo.toml`` (``[dependencies]``, dev, build and workspace ones) and
``requirements*.txt``. A manifest that doesn't parse has no dependencies.

A dependency on another part of the same repository (``local_folder``, T126) names no
package: it needs no version and no approval, and is no new dependency for the merge
policy. A manifest is untrusted, so whatever isn't plainly inside is judged as a package.
"""

import json
import re
import tomllib
from collections.abc import Iterable
from fnmatch import fnmatchcase
from functools import cached_property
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
_CARGO_ELSEWHERE = {"git", "registry", "registry-index", "base"}
"""Keys of a Cargo table that send it elsewhere, or that ``path`` is relative to."""
_CARGO_INHERITED = {"workspace", "features", "default-features", "optional"}
_UV_LOCAL = ({"workspace", "editable", "package"}, {"path", "editable", "package"})
"""The keys of a uv source that is always the local one: with a ``marker``, an ``extra`` or a
``group``, uv takes the registry's package where that doesn't apply."""


Change = dict[str, Any]
"""``manifest``, ``name``, ``before`` and ``after`` (a spec, ``None`` when absent); for a
dependency inside the repository also ``local``, its folder."""
ChangeKey = tuple[str, str, str | None]


def change_key(change: Change) -> ChangeKey:
    return change["manifest"], change["name"], change["after"]


def is_manifest(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatchcase(name, pattern) for pattern in MANIFESTS)


def _python_name(requirement: Any) -> str | None:
    match = _REQUIREMENT.match(requirement) if isinstance(requirement, str) else None
    return re.sub(r"[-_.]+", "-", match.group(1)).lower() if match else None


def as_table(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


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


def parse_manifest(name: str, text: str) -> dict[str, Any]:
    """The manifest file ``name`` (its base name) as a table, empty for ``requirements*.txt``;
    ValueError when it can't be read."""
    if name.endswith(".txt"):
        return {}
    try:
        data = json.loads(text) if name == "package.json" else tomllib.loads(text)
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


class Tree:
    """The regular files of a revision, or of the index for ``""``.

    Git lists nothing outside the repository, below a symlink or in a submodule, and no
    ignored file. So a folder found here is inside, and a manifest found here is one whose
    own dependencies are checked when it changes."""

    def __init__(self, worktree: Path, rev: str = "") -> None:
        self.worktree, self.rev = worktree, rev
        self._data: dict[str, dict[str, Any]] = {}

    @cached_property
    def files(self) -> frozenset[str]:
        listing = ("ls-tree", "-r", "--full-tree", "-z", self.rev)
        args = listing if self.rev else ("ls-files", "-s", "-z")
        entries = run_git(args, self.worktree).check().stdout.split("\0")
        split = [entry.partition("\t") for entry in entries]
        return frozenset(path for mode, _, path in split if mode.startswith("100"))

    @cached_property
    def folders(self) -> frozenset[str]:
        return frozenset(
            path[:at] for path in self.files for at, char in enumerate(path) if char == "/"
        )

    def read(self, path: str) -> str:
        shown = run_git(("show", f"{self.rev}:{path}"), self.worktree)
        return shown.stdout if shown.returncode == 0 else ""

    def data(self, path: str) -> dict[str, Any]:
        """The manifest at ``path``; empty when there is none, or none that can be read."""
        if path not in self._data:
            try:
                text = self.read(path) if path in self.files else ""
                self._data[path] = parse_manifest(path.rsplit("/", 1)[-1], text)
            except ValueError:
                self._data[path] = {}
        return self._data[path]

    def package(self, start: str, path: str, manifest: str) -> str | None:
        """The folder ``path`` leads to from the folder ``start``, when it holds a file
        ``manifest`` and every folder on the way is one of the repository's."""
        if path.startswith(("/", "~")):
            return None
        here = [part for part in start.split("/") if part]
        for part in path.split("/"):
            if part in ("", "."):
                continue
            if part != "..":
                here.append(part)
            elif here:
                here.pop()
            else:
                return None
            if here and "/".join(here) not in self.folders:
                return None
        folder = "/".join(here)
        return folder if _join(folder, manifest) in self.files else None

    def named(self, manifest: str, name: str) -> str | None:
        """The folder of the repository's package ``name`` with a file ``manifest``."""
        for path in sorted(self.files):
            if path.rsplit("/", 1)[-1] != manifest:
                continue
            data = self.data(path)
            python = manifest == "pyproject.toml"
            found = _python_name(as_table(data.get("project")).get("name")) if python else None
            if name == (found if python else data.get("name")):
                return path.rpartition("/")[0]
        return None


def _join(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder else name


def _cargo_table(spec: str) -> dict[str, Any]:
    """The table in a Cargo spec as ``table_specs`` writes it, without its ``version``."""
    _, brace, rest = spec.partition("{")
    try:
        return as_table(json.loads(brace + rest)) if brace else {}
    except (ValueError, RecursionError):
        return {}


def _cargo_root(tree: Tree, folder: str) -> str | None:
    """The manifest of the Cargo workspace that the crate in ``folder`` belongs to."""
    named = as_table(tree.data(_join(folder, "Cargo.toml")).get("package")).get("workspace")
    if isinstance(named, str):
        root = tree.package(folder, named, "Cargo.toml")
        return None if root is None else _join(root, "Cargo.toml")
    while True:
        path = _join(folder, "Cargo.toml")
        if isinstance(tree.data(path).get("workspace"), dict):
            return path
        if not folder:
            return None
        folder = folder.rpartition("/")[0]


def judged(tree: Tree, manifest: str, name: str, spec: str) -> tuple[str, str]:
    """The manifest and the spec that say where a dependency comes from: for Cargo's
    ``{ workspace = true }`` the root's ``[workspace.dependencies]`` entry, if it has one."""
    folder, _, file = manifest.rpartition("/")
    table = _cargo_table(spec) if file == "Cargo.toml" and spec.startswith("{") else {}
    if table.get("workspace") is not True or table.keys() - _CARGO_INHERITED:
        return manifest, spec
    root = _cargo_root(tree, folder)
    if root is None:
        return manifest, spec
    entries = as_table(as_table(tree.data(root).get("workspace")).get("dependencies"))
    if name not in entries:
        return manifest, spec
    return root, table_specs({name: entries[name]})[0][1]


def _uv_folder(tree: Tree, manifest: str, name: str, source: Any) -> str | None:
    """The folder of the package that the ``[tool.uv.sources]`` entry ``source`` names."""
    source = as_table(source)
    # Poetry reads the same manifest but not uv's sources: it would fetch the package.
    if any(path.rsplit("/", 1)[-1] == "poetry.lock" for path in tree.files):
        return None
    if source.get("workspace") is True and source.keys() <= _UV_LOCAL[0]:
        return tree.named("pyproject.toml", name)
    if isinstance(source.get("path"), str) and source.keys() <= _UV_LOCAL[1]:
        return tree.package(manifest.rpartition("/")[0], source["path"], "pyproject.toml")
    return None


def outside_sources(tree: Tree, manifest: str, sources: Any) -> dict[str, Any]:
    """The ``[tool.uv.sources]`` entries that don't name a package of this repository."""
    return {
        name: source
        for name, source in as_table(sources).items()
        if _uv_folder(tree, manifest, _python_name(name) or "", source) is None
    }


def local_folder(tree: Tree, manifest: str, name: str, spec: str) -> str | None:
    """The folder of the dependency when it is another part of this repository (``""``: its
    root), else None. The one place this is decided."""
    manifest, spec = judged(tree, manifest, name, spec)
    folder, _, file = manifest.rpartition("/")
    if file == "Cargo.toml":
        table = _cargo_table(spec)
        path = table.get("path")
        if not isinstance(path, str) or table.keys() & _CARGO_ELSEWHERE:
            return None
        return tree.package(folder, path, file)
    if file == "package.json":
        kind, _, rest = spec.partition(":")
        if kind == "workspace" and re.fullmatch(r"[^/@:\\]+", rest):  # no path and no alias
            return tree.named(file, name)
        # npm decodes the path as a URL, so an escaped ".." would be missed.
        plain = kind in ("file", "link") and not re.search(r"[%?#\\]", rest)
        return tree.package(folder, rest, file) if plain else None
    if file != "pyproject.toml" or "@" in spec.split(";", 1)[0]:  # "name @ https://…"
        return None
    sources = as_table(as_table(as_table(tree.data(manifest).get("tool")).get("uv")).get("sources"))
    source = next((sources[key] for key in sources if _python_name(key) == name), None)
    return _uv_folder(tree, manifest, name, source)


def names_one_version(tree: Tree, change: Change) -> bool:
    """``is_pinned`` for a declared dependency, one a Cargo workspace gives included."""
    return is_pinned(*judged(tree, change["manifest"], change["name"], change["after"]))


def _declared(tree: Tree, path: str) -> dict[str, tuple[str, str | None]]:
    """Each dependency of the manifest at ``path``: its spec, and its folder when it is
    local. Declared twice, one from outside counts and never the local one."""
    found: dict[str, tuple[str, str | None]] = {}
    for name, spec in declared_specs(path.rsplit("/", 1)[-1], tree.read(path)):
        folder = local_folder(tree, path, name, spec)
        if folder is None or name not in found:
            found[name] = (spec, folder)
    return found


def added_dependencies(worktree: Path, base: str, changes: Iterable[ChangedFile]) -> list[str]:
    """The names from outside the repository that the staged index adds to a manifest
    against ``base``, sorted."""
    before, after = Tree(worktree, base), Tree(worktree)
    added: set[str] = set()
    for change in changes:
        if not is_manifest(change.path):
            continue
        was, now = (
            {name for name, (_, folder) in _declared(tree, path).items() if folder is None}
            for tree, path in ((before, change.old_path or change.path), (after, change.path))
        )
        added |= now - was
    return sorted(added)


def changed_manifests(worktree: Path, base: str, head: str = "HEAD") -> list[str]:
    listed = run_git(("diff", "--name-only", "--no-renames", "-z", base, head), worktree)
    return sorted(p for p in listed.check().stdout.split("\0") if p and is_manifest(p))


def unreadable_manifests(worktree: Path, paths: Iterable[str]) -> list[str]:
    """The manifests among ``paths`` that can't be read as they are on the disk, each once; no
    link is followed."""
    found: list[str] = []
    for path in dict.fromkeys(filter(is_manifest, paths)):
        file = worktree / path
        try:
            if file.is_symlink():
                raise ValueError("a link")
            if file.is_file():
                parse_manifest(file.name, file.read_bytes().decode("utf-8"))
        except ValueError:
            found.append(path)
    return found


def dependency_changes(worktree: Path, base: str, head: str = "HEAD") -> list[Change]:
    """Every dependency the manifests change between ``base`` and ``head``, sorted: its spec,
    or where in the repository it is, since the same Python requirement can name a package of
    this repository before and the registry's after. A renamed manifest counts as removed and
    added."""
    old, new = Tree(worktree, base), Tree(worktree, head)
    found: list[Change] = []
    for path in changed_manifests(worktree, base, head):
        before, after = _declared(old, path), _declared(new, path)
        for dep in sorted(before.keys() | after.keys()):
            was, now = before.get(dep, (None, None)), after.get(dep, (None, None))
            if was != now:
                change = {"manifest": path, "name": dep, "before": was[0], "after": now[0]}
                found.append(change if now[1] is None else {**change, "local": now[1] or "."})
    return found

"""What a manifest declares: its dependencies, and the settings that decide where packages come
from. Read with the standard library; a manifest is untrusted, and nothing of it runs."""

import json
import re
import tomllib
from fnmatch import fnmatchcase
from typing import Any

from spoolhq.services.projects.model import MANIFESTS

_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:[\[<>=!~;@ ]|$)")
_NPM_SETTINGS = ("overrides", "resolutions", "pnpm")
_CARGO_SETTINGS = ("patch", "replace")
_CARGO_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")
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


def is_manifest(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatchcase(name, pattern) for pattern in MANIFESTS)


def python_name(requirement: Any) -> str | None:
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
            if name := python_name(item):
                found.append((name, item.strip()))
    return found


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


def declared_names(name: str, text: str) -> set[str]:
    """Every package that the manifest file ``name`` declares, wherever it does; ValueError for
    one that can't be read."""
    more, settings = more_specs(name, text)
    dev = requirement_specs(settings.get("dev-dependencies")) if name == "pyproject.toml" else []
    return {package for package, _ in (*declared_specs(name, text), *more, *dev)}

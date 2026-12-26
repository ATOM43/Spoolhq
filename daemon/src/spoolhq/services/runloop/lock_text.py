"""What SpoolHQ says about dependencies (T97): to the agent, the CLI and the Run tab."""

from typing import Any

from spoolhq.services.runloop.dependencies import Change

SETTINGS = "package settings"
"""The name a change carries that is no dependency but says where packages come from."""
PIN_EXAMPLE = "package.json `1.2.3`, pyproject.toml `name==1.2.3`, Cargo.toml `=1.2.3`"
_FORMS = {
    "package.json": '`"name": "1.2.3"`, or `"name": "workspace:*"` or `"name": "file:../folder"` '
    "for a package of this repository",
    "Cargo.toml": '`name = "=1.2.3"`, or `name = { path = "../folder" }` for a crate of this '
    "repository; `{ workspace = true }` needs such an entry in the root's "
    "`[workspace.dependencies]`",
    "pyproject.toml": '`"name==1.2.3"`, or `"name"` with `name = { workspace = true }` or '
    '`name = { path = "../folder" }` in `[tool.uv.sources]` of the same file for a package of '
    "this repository",
}
"""How a dependency is written in each kind of manifest; any other is a requirements file."""


def listed(changes: list[Change]) -> str:
    def one(change: Change) -> str:
        if change["after"] is None:
            return f"{change['name']} removed from {change['manifest']}"
        python = not change["manifest"].endswith(("package.json", "Cargo.toml"))
        python = python and change["name"] != SETTINGS
        spec = change["after"] if python else f"{change['name']} {change['after']}"
        was = f" (was {change['before']})" if change["before"] is not None else ""
        inside = " (part of this repository)" if change.get("local") else ""
        return f"{spec}{was}{inside} in {change['manifest']}"

    return ", ".join(one(change) for change in changes)


def unreadable_message(paths: list[str]) -> str:
    return f"SpoolHQ can't read {', '.join(paths)}; fix its syntax"


def unpinned_message(changes: list[Change]) -> str:
    """For the agent: each dependency without an exact version, then the form its manifest
    needs."""
    forms = [
        f"In {manifest} write {_FORMS.get(manifest.rsplit('/', 1)[-1], '`name==1.2.3`')}"
        for manifest in dict.fromkeys(change["manifest"] for change in changes)
    ]
    return ". ".join(
        [
            f"Each dependency must name one exact version, not a range: {listed(changes)}",
            *forms,
            "SpoolHQ resolves and locks it",
        ]
    )


_SAID = {
    "lockfile_edited": "the agent edited lockfiles, refused",
    "unpinned": "a dependency without an exact version, sent back",
    "no_lock_command": "dependencies changed but no commands.lock is declared",
    "awaiting_approval": "new dependencies wait for your approval before locking",
    "approved": "new dependencies approved",
    "declined": "new dependencies declined",
    "lock_failed": "the lock command failed",
    "locked": "lockfiles written and committed by SpoolHQ",
    "cargo_restored": "a Cargo.lock that the agent's work changed or created, put back by SpoolHQ",
    "restored": "lockfiles restored from main by SpoolHQ",
}


def describe_lock(lock: dict[str, Any]) -> str:
    """One line for the CLI and the Run tab: what happened, then the dependencies, files,
    approver and SpoolHQ's commit."""
    status = str(lock.get("status", ""))
    parts = [_SAID.get(status, status)]
    if changes := lock.get("dependencies"):
        parts.append(listed(list(changes)))
    if manifest_parts := lock.get("parts"):
        parts.append("for " + ", ".join(manifest_parts))
    if files := lock.get("files"):
        parts.append(", ".join(files))
    if by := lock.get("approved_by"):
        parts.append(f"approved by {by}")
    if commit := lock.get("commit"):
        parts.append(f"SpoolHQ commit {str(commit)[:7]}")
    return " · ".join(parts)

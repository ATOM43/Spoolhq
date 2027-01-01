"""The confirmation of what a repository's plan makes this machine do (T139).

Whoever can push writes the commands in ``.spoolhq/``. Before anything of the project runs, a
person confirms the values that take effect; ``<workspace>/.spoolhq/confirmed.json`` keeps
them, and only this machine has it. ``workspace.settings_to_run`` is the gate that everything
which runs something goes through. See ``docs/project-yaml.md#confirming-the-commands``.
"""

import hashlib
import json
import logging
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from spoolhq.services.projects import two_files, yaml_io
from spoolhq.services.projects.errors import FILE_NAME, NotConfirmed, ProjectError
from spoolhq.services.projects.folders import SETUP_NAME
from spoolhq.services.projects.model import LOCAL_KEYS
from spoolhq.services.projects.plan import Plan
from spoolhq.services.projects.two_files import without

logger = logging.getLogger(__name__)

CONFIRMED_FILE = ".spoolhq/confirmed.json"
SECTIONS = ("commands", "gates", "merge_policy", "limits")
CHANGED_AGAIN = "The repository has other values by now. Check the new ones"
_HIDDEN = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
"""Categories of characters that can't be seen, or that change how others are shown."""
_BLANK_LETTERS = "\u115f\u1160\u2800\u3164\uffa0"
CHECK_FIRST = ".spoolhq/check-first"
"""This file is there while a plan on this machine still has values that came from a repository
and that nobody confirmed (T159)."""
Values = dict[str, Any]


@dataclass(frozen=True)
class Change:
    """One value to check, as text that is safe to show. None: it isn't set."""

    name: str
    before: str | None
    after: str | None


@dataclass(frozen=True)
class Unconfirmed:
    """What waits for the user's confirmation."""

    hash: str
    first: bool
    """Nothing was confirmed before, so ``changes`` has every value that is set."""
    changes: tuple[Change, ...]


def visible(text: str) -> str:
    """``text`` with every character that can't be seen written out (``\\u{202e}``)."""
    return "".join(
        f"\\u{{{ord(c):04x}}}"
        if unicodedata.category(c) in _HIDDEN or (c != " " and c.isspace()) or c in _BLANK_LETTERS
        else c
        for c in text
    )


def _setup(plan: Plan) -> Any:
    """The content of ``setup.json``: as data, or as text when it isn't JSON."""
    try:
        if plan.committed is None:
            path = plan.run_data / ".spoolhq" / SETUP_NAME
            data = path.read_bytes() if path.exists() else None
        else:
            data = plan.committed.read(SETUP_NAME)
    except (OSError, ProjectError):  # refused, so no ticket gets rules from it either
        return None
    try:
        return None if data is None else json.loads(data)
    except (ValueError, RecursionError):
        return (data or b"").decode("utf-8", "replace")


def values_of(name: str, plan: Plan) -> Values:
    """What is confirmed: the values that take effect, defaults included. ProjectError when
    the shared settings don't load."""
    if plan.in_repository:
        settings = two_files.shared_settings(name, plan).model_dump(mode="json")
    else:
        data = without(yaml_io.to_plain(yaml_io.read(plan.run_data / FILE_NAME)), LOCAL_KEYS)
        settings = two_files.on_their_own(name, plan, data).model_dump(mode="json")
    settings["gates"].pop("sandbox")  # this machine's own
    return {**{key: settings[key] for key in SECTIONS}, SETUP_NAME: _setup(plan)}


def hash_of(values: Values) -> str:
    text = json.dumps(values, sort_keys=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def confirmed_values(run_data: Path) -> Values | None:
    """The confirmed values; None without a file, or when it is damaged."""
    try:
        data = json.loads((run_data / CONFIRMED_FILE).read_text(encoding="utf-8"))
        values = data["values"]
        fine = isinstance(values, dict) and data["hash"] == hash_of(values)
    except (OSError, ValueError, RecursionError, KeyError, TypeError):
        return None
    return values if fine else None


def _write(run_data: Path, values: Values) -> None:
    path = run_data / CONFIRMED_FILE
    path.parent.mkdir(exist_ok=True)
    data = {"hash": hash_of(values), "values": values}
    yaml_io.write_atomic(path, json.dumps(data, indent=2) + "\n")


def _same(now: Values, confirmed: Values | None) -> bool:
    return confirmed is not None and hash_of(now) == hash_of(confirmed)


def is_confirmed(name: str, plan: Plan) -> bool:
    return _same(values_of(name, plan), confirmed_values(plan.run_data))


def _has_to_be(plan: Plan) -> bool:
    """Whether the values may be someone else's. On this machine they are the user's own,
    unless they came with a plan that was moved here unconfirmed."""
    return plan.in_repository or (plan.run_data / CHECK_FIRST).exists()


def check_confirmed(name: str, plan: Plan) -> None:
    """NotConfirmed unless what ``plan``'s commit says is what the user confirmed."""
    if _has_to_be(plan) and not is_confirmed(name, plan):
        raise NotConfirmed


def _flat(values: Mapping[str, Any], prefix: str = "") -> Iterator[tuple[str, str]]:
    """Each value that is set, with its dotted name."""
    for key, value in values.items():
        if key == SETUP_NAME and isinstance(value, dict):
            # One level: its keys are the repository's, so two could look alike below it.
            yield from ((f"{key}: {k}", _text(v)) for k, v in value.items())
        elif isinstance(value, dict):
            yield from _flat(value, f"{prefix}{key}.")
        elif value is not None:
            yield f"{prefix}{key}", _text(value)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def unconfirmed(name: str, plan: Plan) -> Unconfirmed | None:
    """What the user has to check before anything runs; None when there is nothing."""
    if not _has_to_be(plan):
        return None
    now, before = values_of(name, plan), confirmed_values(plan.run_data)
    if _same(now, before):
        return None
    old, new = dict(_flat(before or {})), dict(_flat(now))
    changes = tuple(
        Change(visible(key), *(None if v is None else visible(v) for v in (old.get(key), after)))
        for key in [*new, *(key for key in old if key not in new)]
        if (after := new.get(key)) != old.get(key)
    )
    return Unconfirmed(hash_of(now), before is None, changes)


def confirm(name: str, plan: Plan, shown: str) -> None:
    """Confirm the values whose hash is ``shown``, what the user was shown. ProjectError when
    the repository has others by now."""
    if not _has_to_be(plan):
        raise ProjectError(f"the plan of {name!r} is on this machine; there is nothing to confirm")
    values = values_of(name, plan)
    if hash_of(values) != shown:
        raise ProjectError(CHANGED_AGAIN)
    _write(plan.run_data, values)
    if not plan.in_repository:
        (plan.run_data / CHECK_FIRST).unlink()


def confirm_own_commands(name: str, before: Plan, after: Plan) -> None:
    """The user changed commands in SpoolHQ, on top of values that still wait: only the ones
    that differ between the two commits are confirmed."""
    values = confirmed_values(after.run_data)
    if values is None:  # nothing was ever confirmed, so everything is asked for
        return
    try:
        old = values_of(name, before)["commands"]
        changed = {k: v for k, v in values_of(name, after)["commands"].items() if v != old[k]}
        if changed:
            values["commands"] = {**values.get("commands", {}), **changed}
            _write(after.run_data, values)
    except (OSError, ProjectError) as exc:
        extra = {"project": name, "error": str(exc)}
        logger.warning("cannot store the confirmation", extra=extra)


def confirm_own_change(name: str, plan: Plan) -> None:
    """The user made ``plan``'s commit in SpoolHQ, on top of values they had confirmed. When
    this can't be written they are asked, which is safe."""
    try:
        _write(plan.run_data, values_of(name, plan))
    except (OSError, ProjectError) as exc:
        extra = {"project": name, "error": str(exc)}
        logger.warning("cannot store the confirmation", extra=extra)

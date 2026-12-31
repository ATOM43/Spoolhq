"""The settings of a project whose plan is in the repository: what everyone shares comes from
``.spoolhq/project.yaml`` in the default branch's commit, the rest from the workspace's
``project.yaml``. A key in the wrong file is an error, never ignored."""

from collections.abc import Collection, Mapping
from typing import Any

from pydantic import ValidationError
from ruamel.yaml.comments import CommentedMap

from spoolhq.services.projects import yaml_io
from spoolhq.services.projects.committed import CommittedPlan
from spoolhq.services.projects.errors import (
    FILE_NAME,
    SHARED_FILE,
    ProjectError,
    ProjectValidationError,
    format_errors,
)
from spoolhq.services.projects.model import (
    FOLDER_NAME_CONTEXT,
    LOCAL_KEYS,
    SHARED_KEYS,
    SKIP_REPO_CONTEXT,
    Project,
)
from spoolhq.services.projects.plan import Plan

ONLY_LOCAL = "belongs only on this machine"
ONLY_SHARED = f"belongs in the repository's {SHARED_FILE}"


def keys_in(data: Mapping[str, Any], keys: Collection[str]) -> list[str]:
    """Those of ``keys`` (``commands``, ``gates.sandbox``) that ``data`` has."""
    found = []
    for key in keys:
        section, _, name = key.partition(".")
        value = data.get(section)
        if section in data and (not name or (isinstance(value, Mapping) and name in value)):
            found.append(key)
    return found


def without(data: Mapping[str, Any], keys: Collection[str]) -> dict[str, Any]:
    """``data`` without ``keys``, and without a section that they leave empty."""
    rest = dict(data)
    for key in keys_in(data, keys):
        section, _, name = key.partition(".")
        if name:
            rest[section] = {k: v for k, v in rest[section].items() if k != name}
        if not name or not rest[section]:
            del rest[section]
    return rest


def _errors(data: dict[str, Any], prefix: str, context: dict[str, Any]) -> list[str]:
    try:
        Project.model_validate(data, context=context)
    except ValidationError as exc:
        return format_errors(exc, Project, prefix=prefix)
    return []


def _shared_data(committed: CommittedPlan) -> dict[str, Any]:
    text = (committed.read(FILE_NAME) or b"").decode("utf-8")
    data = yaml_io.to_plain(yaml_io.parse(text, SHARED_FILE, untrusted=True))
    if data is None:  # no file, or an empty one: every shared setting has its default
        return {}
    if not isinstance(data, dict):
        raise ProjectError(f"{SHARED_FILE}: expected a mapping of settings")
    return data


def _stand_ins(name: str, plan: Plan) -> dict[str, Any]:
    """What the shared settings lack to be validated on their own."""
    return {"name": name, "repo": str(plan.run_data.absolute())}


def _shared(name: str, plan: Plan) -> tuple[dict[str, Any], list[str]]:
    """The shared settings, and everything that is wrong with them or with the plan."""
    committed = plan.committed
    if committed is None:
        raise ProjectError(f"the plan of {name!r} is not in the repository")
    if problems := committed.problems():
        return {}, problems
    try:
        data = _shared_data(committed)
    except ProjectError as exc:
        return {}, [str(exc)]
    errors = [f"{SHARED_FILE}: {key}: {ONLY_LOCAL}" for key in keys_in(data, LOCAL_KEYS)]
    data = without(data, LOCAL_KEYS)
    context = {FOLDER_NAME_CONTEXT: name, SKIP_REPO_CONTEXT: True}
    return data, errors + _errors({**_stand_ins(name, plan), **data}, SHARED_FILE, context)


def load(name: str, local: dict[str, Any], plan: Plan) -> Project:
    """The project's settings from both files. ProjectValidationError lists the problems of
    both, each with its file."""
    errors = [f"{FILE_NAME}: {key}: {ONLY_SHARED}" for key in keys_in(local, SHARED_KEYS)]
    local = without(local, SHARED_KEYS)
    errors += _errors(local, FILE_NAME, {FOLDER_NAME_CONTEXT: name})
    try:
        shared, problems = _shared(name, plan)
    except ProjectError as exc:  # git can't read it, which a wrong `repo` explains better
        raise ProjectValidationError(errors or [str(exc)]) from exc
    if errors or problems:
        raise ProjectValidationError([*errors, *problems])
    both = {**local, **shared}
    if "gates" in local and "gates" in shared:
        both["gates"] = {**shared["gates"], **local["gates"]}
    # Each part is valid by now, so the repository isn't checked a second time.
    context = {FOLDER_NAME_CONTEXT: name, SKIP_REPO_CONTEXT: True}
    try:
        return Project.model_validate(both, context=context)
    except ValidationError as exc:
        raise ProjectValidationError(format_errors(exc, Project)) from exc


def shared_settings(name: str, plan: Plan) -> Project:
    """The shared settings alone, validated; ProjectValidationError lists what is wrong. What
    only this machine says has a stand-in or its default."""
    data, problems = _shared(name, plan)
    if problems:
        raise ProjectValidationError(problems)
    return on_their_own(name, plan, data)


def on_their_own(name: str, plan: Plan, shared: Mapping[str, Any]) -> Project:
    """The project that only ``shared``, the shared settings, describe."""
    try:
        return Project.model_validate(
            {**_stand_ins(name, plan), **shared}, context={SKIP_REPO_CONTEXT: True}
        )
    except ValidationError as exc:
        raise ProjectValidationError(format_errors(exc, Project)) from exc


def shared_problems(name: str, plan: Plan) -> list[str]:
    """What is wrong with the shared settings, or with the plan as a whole."""
    return _shared(name, plan)[1]


def shared_change(project: Project, plan: Plan) -> dict[str, bytes]:
    """The shared file with the settings of ``project``, for ``change_plan``; empty when every
    shared setting is as it was. Comments, key order and line endings stay."""
    now = shared_settings(project.name, plan)
    if plan.committed is None:
        return {}
    before, after = (without(p.model_dump(mode="json"), LOCAL_KEYS) for p in (now, project))
    if before == after:
        return {}
    text = (plan.committed.read(FILE_NAME) or b"").decode("utf-8")
    doc = yaml_io.parse(text.replace("\r\n", "\n"), SHARED_FILE, untrusted=True)
    if not isinstance(doc, CommentedMap):
        doc = CommentedMap()
    yaml_io.merge(doc, without(project.model_dump(mode="json", exclude_unset=True), LOCAL_KEYS))
    dumped = yaml_io.dump(doc)
    return {FILE_NAME: dumped.replace("\n", "\r\n" if "\r\n" in text else "\n").encode("utf-8")}


def local_part(project: Project) -> dict[str, Any]:
    """The settings of ``project`` that belong in the workspace's file."""
    return without(project.model_dump(mode="json", exclude_unset=True), SHARED_KEYS)

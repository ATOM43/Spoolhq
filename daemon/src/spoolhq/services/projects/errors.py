"""Readable ``project.yaml`` errors: ``project.yaml: <dotted.path>: <message>``."""

import difflib
import types
from typing import Any, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from spoolhq.services.git.sparse import PLAN_DIR as PLAN_DIR

FILE_NAME = "project.yaml"
SHARED_FILE = f"{PLAN_DIR}/{FILE_NAME}"


NOT_CONFIRMED = (
    "This project's commands come from its repository. Check and confirm them before anything runs"
)


class ProjectError(Exception):
    """A project could not be created, loaded or saved; the message says why."""


class ProjectValidationError(ProjectError):
    """``project.yaml`` (or the values given to ``spool init``) is invalid."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors


class NotConfirmed(ProjectError):
    """Nothing of the project may run: its repository's commands aren't confirmed."""

    def __init__(self) -> None:
        super().__init__(NOT_CONFIRMED)


class SpecNotConfirmed(ProjectError):
    """No agent may read ``CONTEXT.md``: it was drafted from the code and nobody checked it."""

    def __init__(self) -> None:
        super().__init__("CONTEXT.md was drafted from the code. Read it and confirm it first")


def move_command(name: str, to: str) -> str:
    return f"spool project move-plan {name} --to {to}"


class PlanStays(ProjectError):
    """``plan`` was changed by hand, which would leave the plan's files behind."""

    def __init__(self, name: str, to: str) -> None:
        super().__init__(
            f"Where the plan is doesn't change with the settings. Run: {move_command(name, to)}"
        )


class PlanMoved(ProjectError):
    """The plan was in the repository, and the default branch has none any more."""

    def __init__(self, name: str) -> None:
        super().__init__(
            "The plan is no longer in the repository. To keep working with it on this machine: "
            + move_command(name, "machine")
        )


def split_error(line: str) -> tuple[str | None, str]:
    """``project.yaml: a.b: message`` -> ``("a.b", "message")``; ``(None, message)`` for a
    line about the whole file. A line about a file in the repository keeps its name."""
    if line.startswith(f"{PLAN_DIR}/"):
        return None, line
    rest = line.removeprefix(f"{FILE_NAME}: ")
    field, sep, message = rest.partition(": ")
    return (field, message) if sep and " " not in field else (None, rest)


def dotted_path(loc: tuple[int | str, ...]) -> str:
    """``("merge_policy", "protected_paths", 0)`` -> ``merge_policy.protected_paths[0]``."""
    path = ""
    for part in loc:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path += f".{part}" if path else part
    return path


def _model_at(model: type[BaseModel], loc: tuple[int | str, ...]) -> type[BaseModel] | None:
    """The model class reached by following ``loc`` (field names only) from ``model``."""
    current: type[BaseModel] = model
    for part in loc:
        field = current.model_fields.get(str(part))
        if field is None:
            return None
        annotation: Any = field.annotation
        if get_origin(annotation) in (Union, types.UnionType):
            annotation = next((arg for arg in get_args(annotation) if arg is not type(None)), None)
        if not (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
            return None
        current = annotation
    return current


def _number(value: Any) -> Any:
    """``0.0`` -> ``0``, so float bounds read like the YAML the user wrote."""
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _message(error: ErrorDetails, model: type[BaseModel]) -> str:
    kind = error["type"]
    ctx = error.get("ctx", {})
    if kind == "missing":
        return "field required"
    if kind == "extra_forbidden":
        parent = _model_at(model, error["loc"][:-1])
        if parent is not None:
            close = difflib.get_close_matches(str(error["loc"][-1]), parent.model_fields, n=1)
            if close:
                return f"unknown key (did you mean {close[0]!r}?)"
        return "unknown key"
    if kind == "value_error":
        return str(ctx["error"])
    if kind == "greater_than":
        return f"must be greater than {_number(ctx['gt'])}"
    if kind == "greater_than_equal":
        return f"must be at least {_number(ctx['ge'])}"
    if kind == "less_than_equal":
        return f"must be at most {_number(ctx['le'])}"
    if kind == "literal_error":
        return f"must be one of {ctx['expected']}"
    message = error["msg"]
    return message[:1].lower() + message[1:]


def format_errors(
    exc: ValidationError, model: type[BaseModel], *, prefix: str | None = FILE_NAME
) -> list[str]:
    """One line per error, all of them, as ``<prefix>: <dotted.path>: <message>``."""
    lines = []
    for error in exc.errors():
        line = f"{dotted_path(error['loc'])}: {_message(error, model)}"
        lines.append(f"{prefix}: {line}" if prefix else line)
    return lines

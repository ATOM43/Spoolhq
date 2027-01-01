"""``ensure_packages()``: the development packages that existing code lacks for lint and tests,
named by one read-only agent run, or the stored answer."""

import hashlib
import json
import threading
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

import spoolhq
from spoolhq.core.globs import glob_matches
from spoolhq.services.agents import AgentRunner
from spoolhq.services.agents.runner import EventCallback, RawCallback
from spoolhq.services.context import (
    ContextError,
    escape_closing_tag,
    render_template,
    template_text,
)
from spoolhq.services.projects import Commands, Project, run_data_dir
from spoolhq.services.projects.manifests import declared_names
from spoolhq.services.stack.asking import StackStep, ask_agent, read_block
from spoolhq.services.stack.choice import (
    Choice,
    StackError,
    code_to_set_up,
    planned_stack,
    read_choice,
    write_choice,
)
from spoolhq.services.stack.existing import SETUP_COMMANDS, CodeFiles, CodeStack, declared
from spoolhq.services.stack.new_stack import LABELS, Line, NewStack, package_key

SETUP_TEMPLATE = "setup.md.j2"
SETUP_MAX_TURNS = 15
MAX_PACKAGES = 10
MAX_TESTS = 100


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    reason: Line
    packages: dict[str, tuple[str, ...]]


def check_packages(
    text: str, files: CodeFiles, code: CodeStack
) -> tuple[tuple[str, NewStack] | None, list[str]]:
    """The reason and the packages in the agent's final message, or what is wrong with it."""
    answer, errors = read_block(text, "setup", _Answer)
    if answer is None:
        return None, errors
    data = {
        "summary": code.summary,
        "languages": code.languages,
        "dependencies": answer.packages,
    }
    try:
        stack = NewStack.model_validate(data)
    except ValidationError as exc:
        return None, [f"<setup> packages: {error['msg']}" for error in exc.errors()]
    there = declared(files, code)
    for language, names in stack.dependencies.items():
        if len(names) > MAX_PACKAGES:
            errors.append(
                f"<setup> packages: {language} has {len(names)} packages, at most {MAX_PACKAGES}"
            )
        known = {package_key(language, name) for name in there[language]}
        errors += [
            f"<setup> packages: {name} is declared in the {LABELS[language]} manifest already"
            for name in names
            if package_key(language, name) in known
        ]
    return (None, errors) if errors else ((answer.reason, stack), [])


def _prompt(
    files: CodeFiles, code: CodeStack, commands: Commands, tests: Sequence[str], errors: list[str]
) -> str:
    def line(value: object, tag: str) -> str:
        # As JSON no name can start a line of its own.
        return escape_closing_tag(json.dumps(value, ensure_ascii=False), tag)

    manifests = [
        {
            "file": manifest.path,
            "language": manifest.language,
            "package_manager": manifest.manager,
            "packages": sorted(
                declared_names(manifest.path.rsplit("/", 1)[-1], files.texts[manifest.path])
            ),
        }
        for manifest in code.manifests
    ]
    values = commands.model_dump()
    variables = {
        "languages": list(code.languages),
        "manifests": [line(manifest, "manifests") for manifest in manifests],
        "commands": [
            line({"name": name, "command": values[name]}, "commands")
            for name in SETUP_COMMANDS
            if values[name]
        ],
        "missing": list(code.missing),
        "tests": [line(path, "test_files") for path in tests],
        "previous_errors": errors or None,
    }
    return render_template(SETUP_TEMPLATE, variables)[0]


def ensure_packages(
    settings: Project,
    runner: AgentRunner,
    *,
    projects_dir: Path,
    home: Path,
    cancel: threading.Event,
    on_raw: RawCallback | None,
    on_event: EventCallback,
    on_retry: Callable[[], None] | None,
) -> StackStep:
    """What the first ticket sets up in existing code. The stored answer counts while the
    manifests, the set commands and the prompt are the same. Raises StackError with the reason
    when it can't be set up, before an agent starts."""
    files, code = code_to_set_up(settings)
    workspace = run_data_dir(settings.name, projects_dir)
    try:
        source = template_text(SETUP_TEMPLATE)
    except (ContextError, OSError, UnicodeDecodeError) as exc:
        raise StackError(str(exc)) from exc
    used = [source, code.model_dump(mode="json"), files.texts, settings.commands.model_dump()]
    inputs = hashlib.sha256(json.dumps(used, sort_keys=True).encode("utf-8")).hexdigest()
    stored = read_choice(workspace)
    if stored is not None and stored.code is not None and stored.inputs == inputs:
        return StackStep(stack=planned_stack(settings, stored), reused="unchanged, reused")
    globs = settings.gates.test_paths
    tests = [path for path in files.paths if any(glob_matches(glob, path) for glob in globs)]
    result = ask_agent(
        settings,
        runner,
        lambda errors: _prompt(files, code, settings.commands, tests[:MAX_TESTS], list(errors)),
        partial(check_packages, files=files, code=code),
        what="setup",
        turns=SETUP_MAX_TURNS,
        home=home,
        cancel=cancel,
        on_raw=on_raw,
        on_event=on_event,
        on_retry=on_retry,
    )
    if result.answer is None:
        return StackStep(error=result.error, run=result)
    reason, stack = result.answer
    choice = Choice(
        template=None,
        stack=stack,
        code=code,
        version=spoolhq.__version__,
        reason=reason,
        inputs=inputs,
    )
    write_choice(workspace, choice)
    return StackStep(stack=planned_stack(settings, choice), run=result)

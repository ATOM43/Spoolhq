"""The contract check: generate a template into a temp folder and run its gates.

No agent is involved: a template passes when the project it generates installs, lints
and tests clean with the commands its ``spoolhq-template.yaml`` declares, and its notes
files pass the notes check a merge runs (``services/notes``). Of the optional commands,
``smoke`` runs as its gate, ``format`` must exit 0, and ``start``, given a free port, must
still be running after ``START_HOLD_S`` (its process group is then stopped).
"""

import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from spoolhq.services.gates import (
    DEFAULT_TIMEOUTS,
    GateRun,
    GateStatus,
    Unsandboxed,
    check_start,
    run_gates,
    try_command,
)
from spoolhq.services.git import GitError, remove_path
from spoolhq.services.notes import FolderFiles, notes_home, notes_problems
from spoolhq.services.templates.contract import TemplateContract, TemplateError, load_contract
from spoolhq.services.templates.generate import check_safe, init_repo, render
from spoolhq.services.templates.sources import ResolvedTemplate, open_template

UNSANDBOXED = Unsandboxed("the template contract check runs a template you chose")
HOW = {GateStatus.FAILED: "exited {code}", GateStatus.TIMED_OUT: "timed out"}


@dataclass(frozen=True)
class CheckResult:
    contract: TemplateContract
    run: GateRun
    notes: tuple[str, ...] = ()
    """The notes check's problems in the generated project."""
    problems: tuple[str, ...] = ()
    """Why a declared ``format`` or ``start`` command fails its check."""

    @property
    def passed(self) -> bool:
        return self.run.passed and not self.notes and not self.problems


def check_template(
    source: str,
    *,
    log_dir: Path,
    ref: str | None = None,
    on_resolved: Callable[[ResolvedTemplate], None] | None = None,
) -> CheckResult:
    """Generate ``source`` into a temp folder, ``git init`` it and run install, lint and
    test there (logs in ``log_dir``), then the notes check. The folder is removed
    afterwards."""
    with open_template(source, ref) as template:
        if on_resolved is not None:
            on_resolved(template)
        contract = load_contract(template.root, template.label)
        check_safe(template.root, template.label)
        work = Path(tempfile.mkdtemp(prefix="spoolhq-template-check-"))
        try:
            project = work / contract.name
            render(template, project, contract.name)
            try:
                init_repo(project, "main", None)
            except GitError as exc:
                raise TemplateError(f"template {template.label!r}: git init failed: {exc}") from exc
            timeouts: dict[str, float] = {
                name: float(seconds) for name, seconds in DEFAULT_TIMEOUTS.items()
            }
            run = run_gates(
                project, contract.commands.gates(), timeouts, log_dir, sandbox=UNSANDBOXED
            )
            notes = tuple(notes_problems(project, notes_home(FolderFiles(project))))
            problems = _optional_problems(contract, project) if run.passed else ()
        finally:
            remove_path(work)
    return CheckResult(contract=contract, run=run, notes=notes, problems=problems)


def _optional_problems(contract: TemplateContract, project: Path) -> tuple[str, ...]:
    """``format`` then ``format_check`` must exit 0 and ``start`` must keep running; run
    once the gates passed."""
    commands, prefix = contract.commands, f"template {contract.name!r}"
    problems = []
    for name in ("format", "format_check"):
        if not (command := getattr(commands, name)):
            continue
        result = try_command(
            "format", command, project, DEFAULT_TIMEOUTS["lint"], sandbox=UNSANDBOXED
        )
        if result.status is not GateStatus.PASSED:
            how = HOW.get(result.status, "couldn't run").format(code=result.exit_code)
            problems.append(f"{prefix}: commands.{name} `{command}` {how}\n{result.excerpt}")
    if commands.start and (problem := check_start(commands.start, project, sandbox=UNSANDBOXED)):
        problems.append(f"{prefix}: commands.start {problem}")
    return tuple(problems)

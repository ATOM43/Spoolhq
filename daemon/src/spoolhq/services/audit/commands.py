"""The project's own commands, run as its gates run them, and what their output names.

An output is read from the gate's log in a temporary folder and never kept: it may hold anything.
"""

import tempfile
from collections import Counter
from pathlib import Path

from spoolhq.services.audit.look import Failed, Look, Measured, NotMeasured
from spoolhq.services.audit.model import finding
from spoolhq.services.gates import (
    GateName,
    GateResult,
    GateStatus,
    clean,
    named_tests,
    problem_files,
    read_total,
    run_gates,
)


def _run(look: Look, gate: GateName) -> tuple[GateResult, str]:
    """The result of a command, run once, and its whole output. NotMeasured when it may not
    run, Failed when it couldn't or took too long."""
    command = getattr(look.settings.commands, gate)
    if look.refused:
        raise NotMeasured(look.refused)
    if not command:
        raise NotMeasured(f"the project has no {gate} command")
    if gate != "install" and (install := look.done.get("install")) is not None:
        # Without an install command the others run, as the gates do.
        if install.numbers.get("passed") != 1 and look.settings.commands.install:
            raise NotMeasured("the install command didn't pass")
    limit = getattr(look.settings.gates.timeouts, gate)
    with tempfile.TemporaryDirectory(prefix="spoolhq-audit-", ignore_cleanup_errors=True) as folder:
        run = run_gates(
            look.worktree,
            {gate: command},
            {gate: limit, "lint": look.settings.gates.timeouts.lint},
            Path(folder),
            sandbox=look.sandbox,
            cancel=look.cancel,
        )
        look.check_cancel()
        result = next(result for result in run.results if result.name == gate)
        output = ""
        if result.log_path is not None:
            output = clean(result.log_path.read_bytes().decode("utf-8", "replace"))
    if gate != "install":  # which has a finding for each of them
        if result.status is GateStatus.TIMED_OUT:
            raise Failed(f"`{command}` didn't end within {limit:g} s")
        if result.status is GateStatus.ERROR:
            raise Failed(result.excerpt)
    return result, output


class _Files:
    """Finds the repository's file that an output means: as written, below the worktree, or the
    only one that ends so, for a command that runs in a subfolder."""

    def __init__(self, look: Look) -> None:
        self._paths = {file.path for file in look.files}
        self._roots = {f"{root.as_posix()}/" for root in (look.worktree, look.worktree.resolve())}
        self._ends: dict[str, list[str]] = {}
        for path in self._paths:
            self._ends.setdefault(path.rpartition("/")[2], []).append(path)

    def find(self, text: str) -> str | None:
        path = text.strip().replace("\\", "/").removeprefix("./")
        for root in self._roots:
            path = path.removeprefix(root)
        if path in self._paths:
            return path
        named = self._ends.get(path.rpartition("/")[2], [])
        ends = [other for other in named if other.endswith(f"/{path}")]
        return ends[0] if len(ends) == 1 else None


def measure_install(look: Look) -> Measured:
    result, _ = _run(look, "install")
    command = f"`{result.command}`"
    if result.status is GateStatus.PASSED:
        return Measured(numbers={"passed": 1})
    if result.status is GateStatus.TIMED_OUT:
        text = f"{command} didn't end within {look.settings.gates.timeouts.install:g} s"
    elif result.status is GateStatus.ERROR:
        text = f"{command} couldn't start: {result.excerpt}"
    else:
        text = f"{command} failed with exit code {result.exit_code}"
    return Measured([finding("install", None, "install", text)], {"passed": 0})


def measure_lint(look: Look) -> Measured:
    result, output = _run(look, "lint")
    if result.status is GateStatus.PASSED:
        return Measured(numbers={"passed": 1, "problems": 0})
    files = _Files(look)
    named = Counter(path for text in problem_files(output) if (path := files.find(text)))
    found = [
        finding(
            "lint",
            path,
            "lint",
            f"{count} lint problem{'' if count == 1 else 's'}",
            number=count,
        )
        for path, count in named.items()
    ]
    if not found:
        text = f"`{result.command}` failed with exit code {result.exit_code} and names no file"
        found = [finding("lint", None, "lint", text)]
    return Measured(found, {"passed": 0, "problems": named.total()})


def measure_tests(look: Look) -> Measured:
    """That there are no tests is found whether or not the command may run."""
    command = look.settings.commands.test
    found = []
    if look.has_tests is False:
        found.append(finding("no_tests", None, "file", "There is no test file"))
    if not command:
        found.append(finding("no_tests", None, "command", "The project has no test command"))
        return Measured(found, part={"reason": "no test ran", "complete": False})
    report = look.settings.gates.coverage_report
    if report is not None:
        _remove(look.worktree, report)
    try:
        result, output = _run(look, "test")
    except NotMeasured as exc:
        if not found:
            raise
        return Measured(found, part={"reason": f"the tests didn't run: {exc}", "complete": False})
    if result.status is GateStatus.PASSED:
        return Measured(found, {"passed": 1, "failing": 0})
    files = _Files(look)
    names = list(dict.fromkeys((*result.failing_tests, *named_tests(output))))
    for name in names:
        path = files.find(name.partition("::")[0].partition(" > ")[0])
        found.append(finding("test", path, name, f"The test fails: {name}"))
    if not names and look.has_tests is not False:
        text = f"`{command}` failed with exit code {result.exit_code} and names no test"
        found.append(finding("test", None, "command", text))
    return Measured(found, {"passed": 0, "failing": len(names)})


def _remove(worktree: Path, report: str) -> None:
    """A report that the repository has isn't one of this run's tests."""
    path = worktree / report
    try:
        if path.parent.resolve().is_relative_to(worktree.resolve()):
            path.unlink(missing_ok=True)
    except (OSError, RuntimeError):  # no file, or a loop of links
        pass


def measure_coverage(look: Look) -> Measured:
    report = look.settings.gates.coverage_report
    tests = look.done.get("tests")
    if report is None:
        raise NotMeasured("project.yaml names no coverage report (gates.coverage_report)")
    if tests is None or tests.numbers.get("passed") != 1:
        raise NotMeasured("the tests didn't pass")
    total = read_total(look.worktree, report)
    if total is None:
        raise Failed(f"the tests wrote no coverage report that can be read at {report}")
    return Measured(numbers={"percent": total})

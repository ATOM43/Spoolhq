"""``pytest --expected-skips SECTION``: fail when the skips differ from ``expected_skips.toml``.

CI passes it, with one section per job. A test that skips without being listed for this
platform fails the run, and so does a listed test that neither skipped nor ran (renamed,
deleted or deselected). It reads pytest's own report objects, not its printed output, and
works under xdist, whose workers forward their reports to the controller.
"""

import sys
import tomllib
from pathlib import Path

import pytest

SKIP_LIST = Path(__file__).with_name("expected_skips.toml")


def expected_skips(section: str, platform: str = sys.platform) -> set[str]:
    entries = tomllib.loads(SKIP_LIST.read_text(encoding="utf-8"))[section]
    return {entry["test"] for entry in entries if platform in entry["platforms"]}


class SkipCheck:
    def __init__(self, section: str) -> None:
        self.section = section
        self.expected = expected_skips(section)
        self.skipped: dict[str, str] = {}
        self.seen: set[str] = set()
        self.problems: list[str] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        self._add(report)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        self._add(report)  # a module-level skip is reported only here, under the file's id

    def _add(self, report: pytest.TestReport | pytest.CollectReport) -> None:
        self.seen.add(report.nodeid)
        if report.skipped and not hasattr(report, "wasxfail"):  # an xfailed test did run
            reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else ""
            self.skipped[report.nodeid] = reason

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        if exitstatus not in (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED):
            return  # interrupted or nothing collected: already a failure
        self.problems = [
            f"unexpected skip: {test} ({self.skipped[test]})"
            for test in sorted(self.skipped.keys() - self.expected)
        ] + [
            f"listed, but neither skipped nor ran: {test}"
            for test in sorted(self.expected - self.seen)
        ]
        if self.problems:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter: pytest.TerminalReporter) -> None:
        if self.problems:
            terminalreporter.section(f"skips differ from {SKIP_LIST.name} [{self.section}]")
            for problem in self.problems:
                terminalreporter.line(problem)
            terminalreporter.line(
                "Make the test run. List it only if it can't run in this job (docs/testing.md)."
            )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--expected-skips",
        metavar="SECTION",
        help="fail unless the skips match this section of tests/expected_skips.toml",
    )


def pytest_configure(config: pytest.Config) -> None:
    section = config.getoption("--expected-skips")
    if section and not hasattr(config, "workerinput"):  # under xdist, only the controller
        config.pluginmanager.register(SkipCheck(section))

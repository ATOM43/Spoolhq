"""A small repository of its own, and audits of it without a daemon."""

import json
import shlex
import sys
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import AgentRunner, FakeRunner
from spoolhq.services.audit import Choice, Finding, Look, Part, PartName, Reading, Report, audit
from spoolhq.services.git import detached_worktree, only_reading, run_git_bytes
from spoolhq.services.projects import init_project, load_project, save_project
from tests.conftest import UNSANDBOXED, plan_transcript, run_git, set_identity

SAY = """\
import pathlib, sys

sys.stdout.buffer.write(pathlib.Path(sys.argv[1]).read_bytes())
sys.exit(int(sys.argv[2]))
"""
TOKEN = "ghp_" + "a1b2c3d4e5f6g7h8i9j0k1l2"
AWS = "AKIA" + "ABCDEFGHIJKLMNOP"


class World:
    def __init__(self, repo: Path, projects_dir: Path, home: Path, tmp_path: Path) -> None:
        self.repo, self.projects_dir, self.home, self.tmp_path = repo, projects_dir, home, tmp_path
        set_identity(repo)
        self.run_data = init_project("demo", repo, projects_dir=projects_dir).path
        self.commands(install=None, lint=None, test=None)
        self.cancel = threading.Event()

    def commit(self, files: Mapping[str, str | bytes | None], message: str = "code") -> str:
        """Commit ``files`` byte for byte, a None deleted, and any name that git can hold."""
        listed = []
        for name, content in files.items():
            if content is None:
                listed.append(b"0 " + b"0" * 40 + b"\t" + name.encode("utf-8", "surrogateescape"))
                continue
            data = content.encode("utf-8") if isinstance(content, str) else content
            sha = run_git_bytes(["hash-object", "-w", "--stdin"], self.repo, stdin=data).strip()
            listed.append(b"100644 " + sha + b"\t" + name.encode("utf-8", "surrogateescape"))
        index = ["-c", "core.protectNTFS=false", "update-index", "-z", "--index-info"]
        run_git_bytes(index, self.repo, stdin=b"\0".join(listed) + b"\0")
        run_git(self.repo, "commit", "--quiet", "--no-verify", "-m", message)
        return run_git(self.repo, "rev-parse", "HEAD").strip()

    def settings(self, change: Callable[[Any], None]) -> None:
        project = load_project("demo", projects_dir=self.projects_dir)
        change(project)
        save_project(project, projects_dir=self.projects_dir)

    def commands(self, **commands: str | None) -> None:
        def change(project: Any) -> None:
            for name, command in commands.items():
                setattr(project.commands, name, command)

        self.settings(change)

    def says(self, output: str, code: int = 1) -> str:
        """A command that prints ``output`` and exits with ``code``."""
        path = self.tmp_path / f"output-{len(list(self.tmp_path.glob('output-*')))}"
        path.write_text(output, encoding="utf-8", newline="\n")
        script = self.tmp_path / "say.py"
        script.write_text(SAY, encoding="utf-8", newline="\n")
        python = Path(sys.executable).as_posix()
        return shlex.join([python, script.as_posix(), path.as_posix(), str(code)])

    def audit(
        self,
        *,
        refused: str | None = None,
        limit_s: int = 60,
        on_part: Callable[[PartName, Part | None], None] = lambda name, part: None,
        runner: AgentRunner | None = None,
        before: Report | None = None,
        choice: Choice | None = None,
        wish: str | None = None,
        code_map: str | None = None,
    ) -> Report:
        commit = run_git(self.repo, "rev-parse", "main").strip()
        path = self.tmp_path / "wt" / "T00"
        settings = load_project("demo", projects_dir=self.projects_dir)
        settings.gates.timeouts.install = settings.gates.timeouts.test = limit_s
        with only_reading(self.repo), detached_worktree(self.repo, path, commit) as worktree:
            look = Look(
                worktree,
                commit,
                settings,
                self.run_data,
                self.home,
                UNSANDBOXED,
                refused=refused,
                cancel=self.cancel,
                before=before,
                choice=choice or Choice(),
            )
            if runner is not None:
                look.reading = Reading(lambda: runner, lambda folder: code_map, wish)
            return audit(look, on_part, lambda: "2027-01-01T00:00:00Z")


@pytest.fixture
def world(git_repo: Path, projects_dir: Path, home: Path, tmp_path: Path) -> World:
    return World(git_repo, projects_dir, home, tmp_path)


TARGET = {"keep": False, "summary": "All in one place.", "folders": [], "rules": []}


def said(*findings: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {"findings": [*findings], "target": TARGET, "earlier": [], **fields}


def block(answer: dict[str, Any]) -> str:
    return f"Done.\n<audit>{json.dumps(answer)}</audit>"


def reader(tmp_path: Path, *answers: dict[str, Any] | str) -> FakeRunner:
    """An agent that gives each of ``answers`` once, in turn."""
    paths = []
    for answer in answers:
        path = tmp_path / f"answer-{len(list(tmp_path.glob('answer-*')))}.jsonl"
        text = answer if isinstance(answer, str) else block(answer)
        paths.append(plan_transcript(path, text))
    return FakeRunner(paths)


def found(report: Report, kind: str) -> list[Finding]:
    return [item for item in report.findings if item.kind == kind]

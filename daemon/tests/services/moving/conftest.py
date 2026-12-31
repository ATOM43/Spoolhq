"""A project with its plan on this machine that has one of everything a move must keep."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from spoolhq.services.moving import move_plan
from spoolhq.services.projects import init_project
from spoolhq.services.projects.committed import CommittedPlan, read_committed
from spoolhq.services.projects.open_move import Place
from spoolhq.services.runs import RunLog
from spoolhq.services.runs.journal import (
    IntegrationState,
    set_integration_state,
    start_integration,
)
from spoolhq.services.tickets import list_tickets
from tests.conftest import GITHUB_URL, commit_file, make_github_remote, run_git, set_identity
from tests.repo_plan import SPEC, snapshot

TODAY = date(2027, 1, 2)
INTO = "docs: move SpoolHQ's plan into the repository"
BACK = "docs: move SpoolHQ's plan out of the repository"

SETTINGS = """\
# SpoolHQ project settings.
# Mine.
name: demo
repo: {repo}  # here
default_branch: main

# Checked by hand.
commands:
  test: "just test"  # quoted
  lint: 'just lint'
agents:
  implementer:
    model: haiku  # cheap
limits:
  # Two are enough.
  gate_retries: 2
git:
  remote: {remote}
gates:
  # Only this machine has a network.
  sandbox:
    network: [smoke]
  # Low for now.
  coverage_floor: 80
run:
  unattended: true
# The end.
"""


def ticket(ticket_id: str, status: str, more: str = "", depends: str = "") -> str:
    return (
        f"---\nid: {ticket_id}\ntitle: Greet {ticket_id}  # a comment\nphase: 2\n"
        f"depends_on: [{depends}]\nstatus: {status}\nestimate_h: 1\nreview_required: true\n{more}"
        "---\n\nSay hello.  \n\n## Done when\n\n- [ ] It says hello\n"
    )


TICKETS = {
    "T01-tagged.md": ticket("T01", "done", "tracker_ref: task-1\n"),
    "T02-merged.md": ticket("T02", "done", depends="T01"),
    "T03-lost.md": ticket("T03", "done"),
    "T04-next.md": ticket("T04", "ready", "tracker_ref: task-4\n").replace("\n", "\r\n"),
    "T05-stuck.md": ticket("T05", "blocked", "tracker_ref: task-5\n"),
    "T06-idea.md": ticket("T06", "draft"),
}
STATUSES = {
    "T01": "done",
    "T02": "done",
    "T03": "done",
    "T04": "ready",
    "T05": "blocked",
    "T06": "draft",
}


@dataclass
class World:
    repo: Path
    workspace: Path
    projects_dir: Path
    bare: Path | None

    def move(self, to: Place) -> None:
        with RunLog(self.workspace, daemon_instance="test") as log:
            move_plan("demo", to, projects_dir=self.projects_dir, run_log=log, today=TODAY)

    def git(self, *args: str) -> str:
        return run_git(self.repo, *args).strip()

    def subjects(self) -> list[str]:
        """Newest first, without what was there before the first move."""
        found = self.git("log", "--format=%s", "main").splitlines()
        return found[: found.index("feat: T02")]

    def committed(self) -> dict[str, bytes]:
        assert (self.git("ls-tree", "main", ".spoolhq") == "") == (not self._committed().files)
        return dict(self._committed().files)

    def _committed(self) -> CommittedPlan:
        return read_committed(self.repo, "main")

    def plan(self) -> dict[str, bytes]:
        """The plan's files in the workspace."""
        root = self.workspace
        paths = [root / "project.yaml", root / "CONTEXT.md", root / "TEMPLATE.md"]
        paths += [root / ".spoolhq/setup.json", *sorted((root / "tickets").iterdir())]
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in paths if p.exists()}

    def statuses(self) -> dict[str, str]:
        found = list_tickets("demo", projects_dir=self.projects_dir)
        assert found.invalid == []
        return {t.id: t.meta.status for t in found.tickets}

    def refs(self) -> dict[str, str | None]:
        found = list_tickets("demo", projects_dir=self.projects_dir)
        return {t.id: t.meta.tracker_ref for t in found.tickets if t.meta.tracker_ref}

    def everything(self) -> object:
        """What a refusal must not change."""
        # refs/spoolhq/ only remembers what was fetched.
        refs = [self.git("for-each-ref", "refs/heads", "refs/remotes", "refs/tags")]
        refs.append(self.git("status", "--porcelain"))
        remote = run_git(self.bare, "for-each-ref") if self.bare is not None else ""
        return snapshot(self.workspace, self.repo), refs, remote


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


@pytest.fixture(params=["local", "github"])
def world(
    request: pytest.FixtureRequest, git_repo: Path, projects_dir: Path, tmp_path: Path
) -> Iterator[World]:
    set_identity(git_repo)
    run_git(git_repo, "config", "core.autocrlf", "false")
    workspace = init_project("demo", git_repo, projects_dir=projects_dir).path
    commit_file(git_repo, "one.py", "1\n", "feat: T01")
    run_git(git_repo, "tag", "ticket/T01")
    merged = commit_file(git_repo, "two.py", "2\n", "feat: T02")
    github = request.param == "github"
    bare = make_github_remote(git_repo, tmp_path / "remote.git") if github else None
    if github:
        run_git(git_repo, "fetch", "--quiet", GITHUB_URL, "+main:refs/remotes/origin/main")
    remote = GITHUB_URL if github else "null"
    write(workspace / "project.yaml", SETTINGS.format(repo=git_repo.as_posix(), remote=remote))
    write(workspace / "CONTEXT.md", SPEC)
    write(workspace / "TEMPLATE.md", "Our template.\n")
    write(workspace / ".spoolhq/setup.json", "{}\n")
    for name, text in TICKETS.items():
        write(workspace / "tickets" / name, text)
    with RunLog(workspace, daemon_instance="test") as log:
        journal(log, "T02", merged)
        journal(log, "T03", "1" * 40)  # a commit that is gone
    yield World(git_repo, workspace, projects_dir, bare)


def journal(log: RunLog, ticket_id: str, commit: str) -> None:
    """A finished delivery of ``ticket_id`` as ``commit``."""
    run = log.start_run(ticket_id)
    row = start_integration(log, run.id, ticket_id, "main", commit)
    set_integration_state(log, row.id, IntegrationState.DONE, commit_sha=commit)


LOCAL = pytest.mark.parametrize("world", ["local"], indirect=True)
GITHUB = pytest.mark.parametrize("world", ["github"], indirect=True)

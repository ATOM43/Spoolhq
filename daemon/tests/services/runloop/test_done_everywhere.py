"""A ticket is done in every clone, because the repository says so, and its tag reaches GitHub
(T138). A local bare repository stands in for GitHub; agents and gates are fakes."""

import json
import logging
from pathlib import Path

import pytest

from spoolhq.services.agents import AgentPolicy, FakeRunner
from spoolhq.services.git import catch_up, fetch, ticket_tags
from spoolhq.services.projects import load_project, open_repository
from spoolhq.services.runloop import (
    Delivery,
    GitHubPoller,
    RunLoop,
    RunLoopError,
    publish_at_start,
    recover_integrations,
    tags_problem,
)
from spoolhq.services.runs import RunRegistry, RunStatus
from spoolhq.services.scheduler import next_ready, used_ids
from spoolhq.services.tickets import list_tickets
from tests.conftest import (
    GITHUB_URL,
    commit_file,
    fake_tool_cmd,
    make_github_remote,
    run_git,
    set_identity,
    write_hook,
)
from tests.repo_plan import REPO_PLAN_ENV, SPEC, commit_plan, confirm_now, ticket_text
from tests.services.runloop.conftest import Hooked, LoopFactory, ManualClock, Transcripts
from tests.services.runloop.test_pull_requests import TOKEN, FakeGitHub
from tests.services.runloop.test_repo_plan_run import open_project

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

REFUSE_TAGS = 'case "$1" in refs/tags/*) echo "no tags today" >&2; exit 1;; esac'
WARNING = "The tag of {} isn't on GitHub yet; SpoolHQ tries again after the next merge"
NO_AGENT = FakeRunner([])


def git(repo: Path, *args: str) -> str:
    return run_git(repo, *args).strip()


def drop_tags(*repos: Path) -> None:
    for repo in repos:
        for ref in git(repo, "for-each-ref", "--format=%(refname)").splitlines():
            if ref.startswith(("refs/tags/", "refs/spoolhq/tags/")):
                git(repo, "update-ref", "-d", ref)


class Team:
    """Clones of one repository on GitHub, each its own project."""

    def __init__(
        self, bare: Path, projects_dir: Path, make_loop: LoopFactory, transcripts: Transcripts
    ) -> None:
        self.bare, self.projects_dir = bare, projects_dir
        self.make_loop, self.transcripts = make_loop, transcripts
        self.clock = ManualClock()

    def clone(self, name: str, *options: str) -> Path:
        path = self.bare.parent / name
        git(self.bare.parent, "clone", "--quiet", *options, self.bare.as_uri(), str(path))
        git(path, "config", f"url.{self.bare.as_posix()}.insteadOf", GITHUB_URL)
        set_identity(path)
        open_project(name, path, self.projects_dir, True)
        return path

    def statuses(self, name: str) -> dict[str, str]:
        listed = list_tickets(name, projects_dir=self.projects_dir)
        assert listed.invalid == []
        return {t.id: t.meta.status for t in listed.tickets}

    def done(self, name: str) -> list[str]:
        return [ticket for ticket, status in self.statuses(name).items() if status == "done"]

    def loop(self, *ids: str, delivery: Delivery | None = None) -> RunLoop:
        """A loop whose agents answer for each of ``ids`` in turn."""
        loop, _ = self.make_loop(
            [self.transcripts.implement({f"{n}.py": "x = 1\n"}) for n in ids],
            [self.transcripts.review("approve", (True,), file=f"{n}.py") for n in ids],
            integrator=delivery or Delivery(clock=self.clock),
        )
        return loop

    def deliver(self, name: str, *ids: str) -> None:
        for ticket_id in ids:
            loop = self.loop(ticket_id)
            run = loop.start(name, ticket_id=ticket_id)
            loop.wait(name, 30)
            latest = loop._project(name)[2].get_run(run.id)
            assert latest.status is RunStatus.DONE, latest.reason

    def fetch(self, name: str) -> None:
        settings = load_project(name, projects_dir=self.projects_dir)
        fetch(settings.repo_path, GITHUB_URL, "main")

    def problem(self, name: str) -> str | None:
        return tags_problem(load_project(name, projects_dir=self.projects_dir))


@pytest.fixture
def team(
    repo: Path,
    projects_dir: Path,
    tmp_path: Path,
    make_loop: LoopFactory,
    transcripts: Transcripts,
    monkeypatch: pytest.MonkeyPatch,
) -> Team:
    monkeypatch.setenv(REPO_PLAN_ENV, "1")
    commands = {"install": fake_tool_cmd("pass"), "test": fake_tool_cmd("pass")}
    plan: dict[str, str | bytes | None] = {
        "project.yaml": json.dumps({"commands": commands}),
        "CONTEXT.md": SPEC,
    }
    for ticket_id in ("T01", "T02", "T03", "T04"):
        plan[f"tickets/{ticket_id}-greet.md"] = ticket_text(ticket_id)
    commit_plan(repo, plan)
    bare = make_github_remote(repo, tmp_path / "remote.git")
    return Team(bare, projects_dir, make_loop, transcripts)


@pytest.mark.parametrize("left", ["both", "notes", "tags"])
def test_a_clone_shows_what_another_delivered(team: Team, left: str) -> None:
    a = team.clone("a")
    team.deliver("a", "T01", "T02")
    if left == "tags":
        git(a, "rm", "--quiet", "-r", "PROGRESS.md", "docs/progress")
        git(a, "commit", "--quiet", "-m", "no notes")
        git(a, "push", "--quiet", "origin", "main")
    b = team.clone("b")
    if left == "notes":
        drop_tags(a, b, team.bare)
    else:
        drop_tags(b)
        assert team.done("b") == ([] if left == "tags" else ["T01", "T02"])
    team.fetch("b")
    assert team.statuses("b") == {"T01": "done", "T02": "done", "T03": "ready", "T04": "ready"}
    following = next_ready(list_tickets("b", projects_dir=team.projects_dir).tickets)
    assert following is not None and following.id == "T03"
    assert git(b, "tag", "--list") == ""  # what was fetched is not the user's
    team.deliver("b", "T03")
    team.fetch("a")
    assert team.done("a") == ["T01", "T02", "T03"]
    # Never written on this machine, and an id isn't given again.
    state = json.loads((team.projects_dir / "a/.spoolhq/ticket-state.json").read_text("utf-8"))
    assert state == {"tickets": {}}
    if left != "notes":
        ids = used_ids("b", team.projects_dir / "b", projects_dir=team.projects_dir)
        assert {"T01", "T02", "T03"} <= set(ids)


def test_an_opened_clone_delivers_after_the_confirmation(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What ``spool init`` makes of a clone (T139), without the development variable."""
    team.clone("a")
    team.deliver("a", "T01")
    monkeypatch.delenv(REPO_PLAN_ENV)
    b = team.bare.parent / "b"
    git(team.bare.parent, "clone", "--quiet", team.bare.as_uri(), str(b))
    git(b, "config", f"url.{team.bare.as_posix()}.insteadOf", GITHUB_URL)
    set_identity(b)
    open_repository("b", b, projects_dir=team.projects_dir, branch="main", remote=GITHUB_URL)
    assert team.statuses("b") == {"T01": "done", "T02": "ready", "T03": "ready", "T04": "ready"}
    with pytest.raises(RunLoopError) as refused:
        team.loop("T02").start("b", "next")
    assert refused.value.code == "not_confirmed"
    confirm_now(team.projects_dir, "b")
    team.deliver("b", "T02")
    team.fetch("a")
    assert team.done("a") == ["T01", "T02"]


def test_the_notes_are_enough_in_a_shallow_clone(team: Team) -> None:
    team.clone("a")
    team.deliver("a", "T01", "T02")
    b = team.clone("b", "--depth=1", "--no-tags")
    assert git(b, "rev-list", "--count", "main") == "1"
    assert team.done("b") == ["T01", "T02"]
    team.fetch("b")
    assert team.done("b") == ["T01", "T02"]


def test_only_a_ticket_s_own_tag_in_main_s_history_counts(team: Team) -> None:
    a = team.clone("a")
    git(a, "checkout", "--quiet", "-b", "side")
    git(a, "tag", "ticket/T01", commit_file(a, "side.txt", "x\n", "side"))
    git(a, "checkout", "--quiet", "main")
    git(a, "tag", "ticket/T02-old")
    git(a, "tag", "T02")
    blob = git(a, "rev-parse", "main:README.md")
    git(a, "tag", "ticket/T03", blob)  # not even a commit
    # The user's own notes say nothing about a ticket.
    commit_file(a, "docs/progress/T04.md", "mine\n", "my notes")
    assert team.done("a") == []
    git(a, "tag", "-a", "-m", "annotated", "ticket/T02")
    assert team.done("a") == ["T02"]


def test_an_old_done_on_this_machine_is_ignored(team: Team) -> None:
    team.clone("a")
    state = team.projects_dir / "a" / ".spoolhq" / "ticket-state.json"
    state.parent.mkdir(exist_ok=True)
    old = {"T01": {"status": "done", "tracker_ref": "x1"}, "T02": {"status": "running"}}
    state.write_text(json.dumps({"tickets": old}), encoding="utf-8", newline="\n")
    assert team.statuses("a")["T01"] == "ready" and team.statuses("a")["T02"] == "running"
    # Whatever the file says, a delivered ticket is done, and keeps the tracker's reference.
    git(team.bare.parent / "a", "tag", "ticket/T02")
    assert team.statuses("a")["T02"] == "done"
    team.deliver("a", "T01")
    assert json.loads(state.read_text("utf-8"))["tickets"]["T01"] == {"tracker_ref": "x1"}


# Before a ticket starts -----------------------------------------------------------------


def test_a_ticket_delivered_meanwhile_is_passed_over(team: Team) -> None:
    team.clone("a")
    team.clone("b")
    team.deliver("a", "T01")
    loop = team.loop("T02")
    run = loop.start("b", "next")  # T01 was the next one until the fetch
    loop.wait("b", 30)
    assert run.ticket_id == "T02"
    team.fetch("b")
    team.deliver("a", "T03")
    loop = team.loop()
    with pytest.raises(RunLoopError, match="T03 is done, not ready"):
        loop.start("b", ticket_id="T03")
    log = loop._project("b")[2]
    assert [r.ticket_id for r in log.list_runs()] == ["T02"]


def test_a_run_goes_on_after_a_ticket_delivered_meanwhile(team: Team) -> None:
    team.clone("a")
    team.clone("b")
    delivered: list[str] = []

    def meanwhile(_policy: AgentPolicy) -> None:
        if not delivered:  # while b writes T01, a delivers T02 and T03
            delivered.extend(["T02", "T03"])
            team.deliver("a", *delivered)

    write, review = team.transcripts.implement, team.transcripts.review
    loop, _ = team.make_loop(
        Hooked(FakeRunner([write({f"{n}.py": "x = 1\n"}) for n in ("T01", "T04")]), meanwhile),
        [review("approve", (True,), file=f"{n}.py") for n in ("T01", "T04")],
        integrator=Delivery(clock=team.clock),
    )
    loop.start("b", "all")
    loop.wait("b", 60)
    runs = loop._project("b")[2].list_runs()
    assert [(r.ticket_id, r.status) for r in runs] == [
        ("T04", RunStatus.DONE),
        ("T01", RunStatus.DONE),
    ]
    assert team.done("b") == ["T01", "T02", "T03", "T04"]


def test_two_that_worked_on_one_ticket_deliver_it_once(team: Team) -> None:
    team.clone("a")
    b = team.clone("b")

    def meanwhile(_policy: AgentPolicy) -> None:
        team.deliver("a", "T01")

    loop, _ = team.make_loop(
        Hooked(FakeRunner([team.transcripts.implement({"other.py": "x = 1\n"})]), meanwhile),
        [team.transcripts.review("approve", (True,), file="other.py")],
        integrator=Delivery(clock=team.clock),
    )
    loop.start("b", ticket_id="T01")
    loop.wait("b", 60)
    run = loop._project("b")[2].list_runs()[0]
    assert run.status is RunStatus.BLOCKED
    assert run.reason == "T01 was delivered by someone else during this run"
    assert team.statuses("b")["T01"] == "done"
    assert git(b, "rev-parse", "main") == git(team.bare, "rev-parse", "main")


def test_offline_the_project_lists_its_tickets_and_a_start_blocks(team: Team) -> None:
    b = team.clone("b")
    team.deliver("b", "T01")
    git(b, "config", "--unset", f"url.{team.bare.as_posix()}.insteadOf")
    git(b, "config", f"url.{(team.bare.parent / 'gone').as_posix()}.insteadOf", GITHUB_URL)
    assert team.done("b") == ["T01"] and team.problem("b") is None
    loop, _ = team.make_loop(NO_AGENT)
    with pytest.raises(RunLoopError, match="T02 is blocked: cannot look whether someone else"):
        loop.start("b", "next")
    assert team.statuses("b")["T02"] == "blocked"
    with pytest.raises(RunLoopError, match="T02 stays blocked: cannot look"):
        loop.unblock("b", "T02", "again")
    git(b, "config", f"url.{team.bare.as_posix()}.insteadOf", GITHUB_URL)
    git(b, "config", "--unset", f"url.{(team.bare.parent / 'gone').as_posix()}.insteadOf")
    team.clone("a")
    team.deliver("a", "T02")
    with pytest.raises(RunLoopError, match="T02 is done, not blocked"):
        loop.unblock("b", "T02", "again")


def test_a_ticket_whose_merge_is_gone_says_so(team: Team) -> None:
    a = team.clone("a")
    before = git(a, "rev-parse", "main")
    team.deliver("a", "T01")
    merged = git(a, "rev-parse", "ticket/T01")
    git(team.bare, "update-ref", "refs/heads/main", before)
    git(a, "reset", "--quiet", "--hard", before)
    loop, _ = team.make_loop(NO_AGENT)
    log = loop._project("a")[2]
    runs = len(log.list_runs())
    gone = f"T01 was merged before as {merged[:7]}, which isn't in main any more. Delete the tag "
    for mode in ("next", "all"):
        with pytest.raises(RunLoopError) as refused:
            loop.start("a", mode)  # type: ignore[arg-type]
        assert str(refused.value) == f"{gone}ticket/T01, also on GitHub, to build it again"
    assert team.statuses("a")["T01"] == "ready" and len(log.list_runs()) == runs
    git(a, "tag", "--delete", "ticket/T01")
    git(team.bare, "update-ref", "-d", "refs/tags/ticket/T01")
    team.deliver("a", "T01")
    assert team.done("a") == ["T01"]


def test_a_merge_that_is_gone_stops_a_plan_on_the_machine_too(
    make_loop: LoopFactory, transcripts: Transcripts, clock: ManualClock, repo: Path, project: Path
) -> None:
    before = git(repo, "rev-parse", "main")
    git(repo, "tag", "ticket/T02", commit_file(repo, "old.py", "x = 1\n", "T02: old"))
    git(repo, "reset", "--quiet", "--hard", before)
    commit = git(repo, "rev-parse", "ticket/T02")[:7]
    loop, _ = make_loop(
        [transcripts.implement()], [transcripts.review("approve")], integrator=Delivery(clock=clock)
    )
    expected = (
        f"T02 was merged before as {commit}, which isn't in main any more. "
        "Delete the tag ticket/T02 to build it again"
    )
    with pytest.raises(RunLoopError) as refused:
        loop.start("demo", ticket_id="T02")
    assert str(refused.value) == expected
    loop.start("demo", "all")  # T01 is merged, and the run stops before T02
    loop.wait("demo", 30)
    log = loop._project("demo")[2]
    [run] = log.list_runs()
    assert (run.ticket_id, run.status) == ("T01", RunStatus.DONE)
    texts = [e.payload.get("text") for e in log.events_since(0, run_id=run.id, limit=1000)]
    assert f"T02 · not started · {expected}" in texts


# Tags -----------------------------------------------------------------------------------


def test_a_tag_that_wasnt_pushed_arrives_with_the_next_merge(team: Team) -> None:
    a = team.clone("a")
    write_hook(team.bare, "update", REFUSE_TAGS)
    team.deliver("a", "T01")
    assert team.done("a") == ["T01"] and git(team.bare, "tag", "--list") == ""
    assert team.problem("a") == WARNING.format("T01")
    team.deliver("a", "T02")
    assert team.problem("a") == WARNING.format("T01 and T02").replace("tag ", "tags ").replace(
        "isn't", "aren't"
    )
    (team.bare / "hooks" / "update").unlink()
    team.deliver("a", "T03")
    assert git(team.bare, "tag", "--list").split() == ["ticket/T01", "ticket/T02", "ticket/T03"]
    assert team.problem("a") is None
    assert git(team.bare, "rev-parse", "ticket/T01") == git(a, "rev-parse", "ticket/T01")


def test_a_restart_pushes_them_too_also_of_a_plan_on_the_machine(
    team: Team, project: Path, repo: Path
) -> None:
    team.clone("a")
    write_hook(team.bare, "update", REFUSE_TAGS)
    team.deliver("a", "T01")
    git(repo, "pull", "--quiet", str(team.bare), "main")
    settings = json.loads(json.dumps({"name": "demo", "repo": str(repo)}))
    settings["git"] = {"remote": GITHUB_URL}
    (project / "project.yaml").write_text(json.dumps(settings), encoding="utf-8", newline="\n")
    fetch(repo, GITHUB_URL, "main")
    git(repo, "tag", "ticket/T07")
    (team.bare / "hooks" / "update").unlink()
    publish_at_start(["a", "nope", "demo"], team.projects_dir).join(60)
    assert git(team.bare, "tag", "--list").split() == ["ticket/T01", "ticket/T07"]
    assert team.problem("a") is None and team.problem("demo") is None


def test_a_remote_tag_with_another_commit_stays(
    team: Team, caplog: pytest.LogCaptureFixture
) -> None:
    a = team.clone("a")
    theirs = git(team.bare, "rev-parse", "main~1")
    git(team.bare, "tag", "ticket/T09", theirs)
    git(a, "tag", "ticket/T09", "main")
    ours = git(a, "rev-parse", "ticket/T09")
    with caplog.at_level(logging.WARNING):
        team.deliver("a", "T01", "T02")
    assert git(team.bare, "rev-parse", "ticket/T09") == theirs
    assert git(a, "rev-parse", "ticket/T09") == ours
    assert sum("at another commit" in record.message for record in caplog.records) == 1
    assert team.problem("a") is None


def test_the_users_own_tags_never_change(team: Team) -> None:
    a = team.clone("a")
    git(a, "config", "fetch.pruneTags", "true")
    git(a, "config", "fetch.prune", "true")
    git(a, "config", "push.followTags", "true")
    first = git(a, "rev-parse", "main~1")
    git(team.bare, "tag", "v1", "main")
    git(team.bare, "tag", "v2", "main")
    git(team.bare, "tag", "ticket/T08", "main")
    mine = {"v1": first, "ticket/notes": first, "ticket/T01-old": first, "own": first}
    for name, commit in mine.items():
        git(a, "tag", name, commit)
    git(a, "tag", "-a", "-m", "mine", "signed", first)
    before = git(a, "for-each-ref", "refs/tags/")
    on_github = git(team.bare, "for-each-ref", "refs/tags/")
    team.deliver("a", "T01")
    team.fetch("a")
    assert "T08" in ticket_tags(a).remote
    git(team.bare, "update-ref", "-d", "refs/tags/ticket/T08")
    team.fetch("a")
    assert "T08" not in ticket_tags(a).remote  # forgotten with the remote's
    for repo, was in ((a, before), (team.bare, on_github.replace("ticket/T08", ""))):
        now = git(repo, "for-each-ref", "refs/tags/").splitlines()
        rest = [line for line in now if not line.endswith("ticket/T01")]
        assert rest == [line for line in was.splitlines() if "refs/tags/" != line.split("\t")[1]]


def test_a_pull_request_merged_on_github_is_done_in_both(
    team: Team, repo: Path, registry: RunRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SPOOLHQ_GITHUB_TOKEN", TOKEN)
    text = ticket_text("T01", extra="review_required: true\n")
    commit_plan(repo, {"tickets/T01-greet.md": text})
    git(repo, "push", "--quiet", str(team.bare), "main")
    team.clone("a")
    team.clone("b")
    fake = FakeGitHub(team.bare)
    loop = team.loop("T01", delivery=Delivery(clock=team.clock, github=fake.client))
    loop.start("a", ticket_id="T01")
    loop.wait("a", 30)
    assert team.statuses("a")["T01"] == "awaiting_approval"
    merge = fake.merge(1)
    poller = GitHubPoller(loop, registry, github=fake.client, clock=team.clock)
    assert poller.sync("a") == [f"T01: PR #1 merged as {merge[:7]}; tagged ticket/T01"]
    team.fetch("b")
    assert team.done("a") == team.done("b") == ["T01"]
    assert ticket_tags(team.bare).local == {"T01": merge}


# Crashes and a checkout that can't follow -------------------------------------------------


class Crash(BaseException):
    """Not an Exception, so nothing cleans up after it."""


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("state", ["pushed", "advanced", "tagged"])
def test_a_stop_during_the_delivery_is_finished(
    team: Team, worktrees: Path, state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = team.clone("a")

    def checkpoint(reached: str) -> None:
        if reached == state:
            raise Crash

    loop = team.loop("T01", delivery=Delivery(clock=team.clock, checkpoint=checkpoint))
    loop.start("a", ticket_id="T01")
    loop.wait("a", 30)
    settings = load_project("a", projects_dir=team.projects_dir)
    after = RunRegistry.start(team.projects_dir, daemon_instance="after")
    try:
        log = after.get("a").run_log
        [action] = recover_integrations(log, settings, team.projects_dir, worktrees)
        commit = git(team.bare, "rev-parse", "main")
        assert action == f"T01: finished, pushed as {commit[:7]}"
        assert log.list_runs()[0].status is RunStatus.DONE
    finally:
        after.close()
    assert team.done("a") == ["T01"] and team.problem("a") is None
    assert git(a, "rev-parse", "main") == commit == git(team.bare, "rev-parse", "ticket/T01")
    state_file = team.projects_dir / "a" / ".spoolhq" / "ticket-state.json"
    assert json.loads(state_file.read_text("utf-8")) == {"tickets": {}}


def test_a_dirty_checkout_that_couldnt_follow_hides_nothing(team: Team) -> None:
    a = team.clone("a")
    before = git(a, "rev-parse", "main")

    def checkpoint(reached: str) -> None:
        if reached == "committed":
            (a / "README.md").write_text("mine\n", encoding="utf-8", newline="\n")

    loop = team.loop("T01", delivery=Delivery(clock=team.clock, checkpoint=checkpoint))
    loop.start("a", ticket_id="T01")
    loop.wait("a", 30)
    assert git(a, "rev-parse", "main") == before != git(team.bare, "rev-parse", "main")
    assert loop._project("a")[2].list_runs()[0].status is RunStatus.DONE
    assert team.done("a") == ["T01"] and team.problem("a") is None
    git(a, "checkout", "--quiet", "--", "README.md")
    catch_up(a, GITHUB_URL, "main")
    assert team.done("a") == ["T01"]

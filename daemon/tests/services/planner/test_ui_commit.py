"""Approval commits the plan's UI spec and its reference images (T105)."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.planner import (
    PLAN_FILE,
    PlanInvalid,
    PlannerError,
    PlanOverview,
    UiCommit,
    approval,
    approve_plan,
    plan_overview,
    ui_commit,
)
from spoolhq.services.planner.ui_claims import RECORD_FILE
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.tickets import list_tickets
from tests.conftest import PNG, REFERENCES, UI_SPEC, commit_file, run_git

SPEC = "docs/ui/spec.md"
HOME = "docs/ui/screens/home.md"
PARTS = "docs/ui/screens/parts.md"
TWO = UI_SPEC + "\n## Screen: parts\nroute: /parts\nstatus: new\nreference: none\n\nOne part.\n"
PART = "status: new\nreference: none\n\nOne part.\n"
BUILT = TWO.replace(PART, "status: existing\nsource: p.tsx\nreference: none\n").replace(
    "route: /\nstatus: new\n", "route: /\nstatus: new\nfrom: parts\n"
)


class Demo:
    def __init__(self, workspace: Path, repo: Path, projects_dir: Path) -> None:
        self.workspace, self.repo, self.projects_dir = workspace, repo, projects_dir

    def draft(self, spec: str | None = UI_SPEC) -> None:
        """One draft of a plan with a UI, and ``UI.md``."""
        text = "---\nid: T01\ntitle: X\nphase: 0\nstatus: draft\nestimate_h: 2\n---\n\n"
        ticket = self.workspace / "tickets" / "T01-x.md"
        ticket.write_text(f"{text}## Done when\n- [ ] ok\n", encoding="utf-8")
        plan = self.workspace / PLAN_FILE
        plan.parent.mkdir(exist_ok=True)
        plan.write_text(json.dumps({"tickets": {}, "ui_spec": {"done": []}}), encoding="utf-8")
        if spec is not None:
            (self.workspace / "UI.md").write_text(spec, encoding="utf-8", newline="")

    def approve(self) -> list[str]:
        """The lines it reports."""
        lines: list[str] = []
        ids = approve_plan("demo", projects_dir=self.projects_dir, report=lines.append)
        assert ids == ("T01",) and self.status() == "ready"
        return lines

    def refused(self, message: str) -> None:
        with pytest.raises(PlannerError, match=message):
            approve_plan("demo", projects_dir=self.projects_dir)
        assert self.status() == "draft"

    def status(self) -> str:
        [ticket] = list_tickets("demo", projects_dir=self.projects_dir).tickets
        return ticket.meta.status

    def overview(self) -> PlanOverview:
        return plan_overview("demo", projects_dir=self.projects_dir)

    def edited(self) -> list[str]:
        return [w.message for w in self.overview().warnings if w.code == "ui_spec_edited"]

    def log(self) -> list[str]:
        """The subjects on ``main`` since the first commit, newest first."""
        return run_git(self.repo, "log", "--format=%s", "main").splitlines()[:-1]

    def show(self, path: str) -> str:
        return run_git(self.repo, "show", f"main:{path}")

    def image(self, name: str, data: bytes = PNG) -> None:
        path = self.repo / REFERENCES / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


@pytest.fixture
def demo(ui_project: Path, git_repo: Path, projects_dir: Path, git_identity: None) -> Demo:
    return Demo(ui_project, git_repo, projects_dir)


def test_one_commit_with_the_spec_and_its_screens(demo: Demo) -> None:
    demo.draft(TWO)
    assert demo.overview().ui_commit == UiCommit(True, (), REFERENCES)
    [line] = demo.approve()
    sha = run_git(demo.repo, "rev-parse", "main")[:7]
    assert line == f"committed the UI spec to docs/ui ({sha})"
    assert demo.log() == ["docs: UI spec for the approved plan"]
    changed = run_git(demo.repo, "show", "--format=", "--name-only", "main").split()
    assert changed == [HOME, PARTS, SPEC]
    assert demo.show(HOME).endswith(UI_SPEC[UI_SPEC.index("## Screen: home") :] + "\n")
    assert run_git(demo.repo, "status", "--porcelain") == ""


def test_the_same_spec_again_commits_nothing(demo: Demo) -> None:
    demo.draft()
    demo.approve()
    demo.draft(UI_SPEC.replace("\n", "\r\n"))
    (demo.repo / "mine.txt").write_text("x", encoding="utf-8")  # nothing to commit: no matter
    assert demo.overview().ui_commit is None
    assert demo.approve() == [] and len(demo.log()) == 1


def test_a_finished_screen_keeps_its_text_and_a_gone_one_goes(demo: Demo) -> None:
    demo.draft(TWO)
    demo.approve()
    commit_file(demo.repo, "p.tsx", "x\n", "T01: built")
    demo.draft(BUILT)
    demo.approve()
    assert "status: existing\nsource: p.tsx\n" in demo.show(PARTS)
    assert demo.show(PARTS).endswith("\n\nOne part.\n")
    demo.draft()
    demo.approve()
    assert not (demo.repo / PARTS).exists() and (demo.repo / HOME).exists()
    assert "parts" not in demo.show(SPEC)


def test_a_kept_description_that_doesnt_fit_is_refused(demo: Demo) -> None:
    demo.draft(TWO)
    demo.approve()
    commit_file(demo.repo, "p.tsx", "x\n", "T01: built")
    commit_file(demo.repo, PARTS, demo.show(PARTS) + "## Mine\nx\n", "my edit")
    demo.draft(BUILT)
    [problem] = demo.overview().problems
    assert problem.code == "ui_spec_invalid"
    assert problem.message.startswith("A description kept from docs/ui/screens on main doesn't fit")
    assert problem.message.endswith(" Fix its file")
    demo.refused("doesn't fit: section 'Mine'")


@pytest.mark.parametrize("path", [SPEC, HOME])
def test_a_file_of_the_users_stops_the_approval(demo: Demo, path: str) -> None:
    (demo.repo / path).parent.mkdir(parents=True)
    commit_file(demo.repo, path, "# Our UI\n", "ours")
    demo.draft()
    demo.refused(f"{path} on main isn't SpoolHQ's")
    assert demo.log() == ["ours"] and demo.show(path) == "# Our UI\n"


def test_a_screen_file_of_the_users_that_isnt_in_the_way_stays(demo: Demo) -> None:
    (demo.repo / PARTS).parent.mkdir(parents=True)
    commit_file(demo.repo, PARTS, "# Notes\n", "ours")
    demo.draft()
    demo.approve()
    assert demo.show(PARTS) == "# Notes\n"


def test_a_missing_identity_changes_nothing(
    ui_project: Path, git_repo: Path, projects_dir: Path, isolated_git: None
) -> None:
    demo = Demo(ui_project, git_repo, projects_dir)
    demo.image("a.png")
    demo.draft()
    demo.refused("cannot commit the UI spec: git user.name/user.email not set")
    assert run_git(git_repo, "status", "--porcelain", "-uall") == f"?? {REFERENCES}/a.png\n"
    (git_repo / REFERENCES / "a.png").unlink()
    demo.refused("cannot commit the UI spec: git user.name/user.email not set")
    assert demo.log() == []


def test_only_new_images_are_added(demo: Demo) -> None:
    commit_file(demo.repo, ".gitignore", "*.tmp.png\n", "ignore")
    for name in ("a.png", "sub/b.JPG", "c.tmp.png"):
        (demo.repo / REFERENCES / name).parent.mkdir(parents=True, exist_ok=True)
        demo.image(name)
    demo.draft()
    images = (f"{REFERENCES}/a.png", f"{REFERENCES}/sub/b.JPG")
    assert demo.overview().ui_commit == UiCommit(True, images, REFERENCES)
    first, _ = demo.approve()
    assert first.startswith(f"committed 2 images from {REFERENCES} (")
    assert demo.log()[:2] == [
        "docs: UI spec for the approved plan",
        "docs: add UI reference images",
    ]
    added = run_git(demo.repo, "show", "--format=", "--name-only", "main~1").split()
    assert added == list(images)


@pytest.mark.parametrize("name", ["app.py", f"{REFERENCES}/notes.txt", f"{REFERENCES}/fake.png"])
def test_any_other_uncommitted_file_stops_it(demo: Demo, name: str) -> None:
    demo.image("a.png")
    if name == "app.py":
        commit_file(demo.repo, name, "x\n", "code")
    before = demo.log()
    (demo.repo / name).write_text("mine\n", encoding="utf-8")
    demo.draft()
    demo.refused(rf"has uncommitted changes; commit or stash them first:\n  .. {name}$")
    assert demo.log() == before
    assert "a.png" in run_git(demo.repo, "status", "--porcelain", "-uall")


def test_a_failure_after_the_commit_and_then_again(
    demo: Demo, monkeypatch: pytest.MonkeyPatch
) -> None:
    demo.draft()

    def fail(*_args: object) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patched:
        patched.setattr(approval, "replace_all", fail)
        demo.refused("disk full. The UI spec is already committed$")
    assert len(demo.log()) == 1
    assert demo.approve() == [] and len(demo.log()) == 1


@pytest.fixture
def moves(demo: Demo, monkeypatch: pytest.MonkeyPatch) -> Callable[[int], None]:
    """``main`` gets a commit just before each of the first ``times`` tries."""

    def set_up(times: int) -> None:
        real, done = ui_commit.commit_files, []

        def move(*args: object, **kwargs: object) -> str | None:
            if len(done) < times:
                done.append(commit_file(demo.repo, f"t{len(done)}.py", "x\n", "a ticket"))
            return real(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(ui_commit, "commit_files", move)

    return set_up


def test_a_branch_that_moves_once_keeps_both_changes(
    demo: Demo, moves: Callable[[int], None]
) -> None:
    demo.draft()
    moves(1)
    demo.approve()
    assert demo.log() == ["docs: UI spec for the approved plan", "a ticket"]
    assert (demo.repo / HOME).exists() and (demo.repo / "t0.py").exists()


def test_a_branch_that_keeps_moving_is_refused(demo: Demo, moves: Callable[[int], None]) -> None:
    demo.draft()
    demo.image("a.png")
    moves(9)
    demo.refused(r"main moved 3 times .*\. The reference images are already committed$")
    assert demo.log() == [*["a ticket"] * 3, "docs: add UI reference images"]


def test_another_branch_that_is_checked_out_stays_as_it_is(demo: Demo) -> None:
    run_git(demo.repo, "checkout", "--quiet", "-b", "other")
    demo.image("a.png")
    demo.draft()
    assert demo.overview().ui_commit == UiCommit(True, (), REFERENCES)
    demo.approve()
    assert demo.log() == ["docs: UI spec for the approved plan"]
    assert not (demo.repo / SPEC).exists()
    assert run_git(demo.repo, "status", "--porcelain", "-uall") == f"?? {REFERENCES}/a.png\n"


def test_a_file_changed_on_main_gives_a_warning(demo: Demo) -> None:
    demo.draft(TWO)
    demo.approve()
    record = json.loads((demo.workspace / RECORD_FILE).read_text("utf-8"))
    assert set(record["committed"]) == {SPEC, HOME, PARTS}
    demo.draft(TWO)
    assert demo.edited() == []
    commit_file(demo.repo, HOME, demo.show(HOME) + "Mine.\n", "my edit")
    replaced = f"{HOME} was changed after SpoolHQ wrote it. Approving replaces it"
    assert demo.edited() == [replaced] and demo.overview().problems == ()
    commit_file(demo.repo, PARTS, demo.show(PARTS) + "Mine.\n", "my edit")
    demo.draft()
    gone = f"{PARTS} was changed after SpoolHQ wrote it. Approving deletes it"
    assert demo.edited() == [replaced, gone]
    demo.approve()
    assert "Mine." not in demo.show(HOME)
    demo.draft()
    assert demo.edited() == []


@pytest.mark.parametrize("why", ["no ui", "switched off", "old draft"])
def test_without_a_ui_nothing_is_committed(demo: Demo, why: str) -> None:
    demo.draft()
    demo.approve()
    demo.draft("# UI spec\n\n## No UI\nA tool.\n" if why == "no ui" else TWO)
    demo.image("a.png")
    if why == "old draft":
        (demo.workspace / PLAN_FILE).write_text('{"tickets": {}}', encoding="utf-8")
    elif why == "switched off":
        settings = load_project("demo", projects_dir=demo.projects_dir)
        settings.context.ui_spec = False
        save_project(settings, projects_dir=demo.projects_dir)
    assert demo.overview().ui_commit is None
    assert demo.approve() == [] and len(demo.log()) == 1
    assert (demo.repo / HOME).exists()


def test_several_errors_are_counted(demo: Demo) -> None:
    demo.draft(UI_SPEC.replace("route: /\nstatus: new\n", "route: x\nstatus: odd\nmore: 1\n"))
    [problem] = demo.overview().problems
    assert problem.message == (
        "UI.md has errors: screen 'home', line 12: route must be a path like /projects/:id, or"
        " none, not 'x' (and 2 more). Fix it, or generate the plan again"
    )
    with pytest.raises(PlanInvalid):
        approve_plan("demo", projects_dir=demo.projects_dir)

"""Discarding a feature puts ``UI.md`` and its record back as they were before its design run."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.planner import add_feature, discard_feature, feature_detail
from spoolhq.services.planner.discarding import Drafts
from spoolhq.services.planner.ui_before import BEFORE_FILE
from spoolhq.services.planner.ui_claims import RECORD_FILE, UI_SPEC_FILE
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import PlanJobs, ui_spec
from spoolhq.services.runs import RunStatus
from spoolhq.services.tickets import TicketError
from tests.conftest import design_answer
from tests.repo_plan import snapshot
from tests.services.runloop.test_feature_ui import (
    ANSWER,
    DAY,
    EXAMPLE,
    FINES,
    IMAGES,
    PRODUCT,
    Library,
    changes,
    edit_brief,
    in_repository,  # noqa: F401 - a fixture
    library,  # noqa: F401 - a fixture
    planned,
)

State = tuple[bytes | None, bytes | None]
NOTHING: State = (None, None)
LATER = changes(FINES.replace("fines", "payments"))
FAILED = ("Nothing.", "Nothing.")
"""The planner's two answers when its run fails after the design run."""
OLD = "The drafts of F01 changed. Look at them again"


def state(at: Library) -> State:
    found = [at.workspace / name for name in (UI_SPEC_FILE, RECORD_FILE)]
    draft, record = (path.read_bytes() if path.exists() else None for path in found)
    return draft, record


def kept(at: Library) -> Path:
    return at.workspace / BEFORE_FILE


def discard(at: Library, *edited: str, feature: str = "F01") -> Drafts:
    gone = discard_feature("demo", feature, edited, projects_dir=at.projects)
    assert not [path for path in at.workspace.rglob(".*.plan-*")]
    return gone


def edited(at: Library, feature: str = "F01") -> tuple[str, ...]:
    return feature_detail("demo", feature, projects_dir=at.projects).drafts.edited


def second_feature(at: Library) -> None:
    add_feature("demo", "Payments", "A fine can be paid.", projects_dir=at.projects, today=DAY)


def plan_second(at: Library) -> None:
    _, run = at.plan(LATER, tickets=[planned("T04", "payments")], feature="F02")
    assert run.status is RunStatus.DONE, run.reason


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def start_from(at: Library, kind: str) -> State:
    """What lies there before the feature is planned."""
    draft = EXAMPLE.encode()
    record: dict[str, Any] = {"draft": sha(draft), "committed": {"docs/ui/spec.md": "x"}}
    if kind == "none":
        return NOTHING
    if kind != "own":
        draft = draft.replace(b"An overdue loan", "Every l\u00f6an".encode())
        draft = draft.replace(b"\n", b"\r\n") if kind == "crlf" else draft
        record["approved"] = sha(draft)
    text = json.dumps(record).replace(", ", ",\r\n" if kind == "crlf" else ",\n")
    (at.workspace / RECORD_FILE).parent.mkdir(exist_ok=True)
    (at.workspace / RECORD_FILE).write_bytes(text.encode())
    at.draft.write_bytes(draft)
    return draft, text.encode()


KINDS = ["none", "own", "edited and approved", "crlf"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("times", ["once", "twice", "after another brief"])
def test_both_files_are_what_they_were(
    library: Library,  # noqa: F811
    kind: str,
    times: str,
) -> None:
    before = start_from(library, kind)
    everything = snapshot(library.workspace / ".spoolhq", library.workspace / "tickets")
    library.plan(ANSWER)
    if times == "twice":
        library.plan()
    elif times == "after another brief":
        edit_brief(library, "Another text.")
        library.plan(ANSWER)
    assert state(library) != before and edited(library) == ()
    assert discard(library).edited == ()
    assert state(library) == before
    assert snapshot(library.workspace / ".spoolhq", library.workspace / "tickets") == everything


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", ["failed", "cancelled"])
def test_a_design_run_without_a_plan(
    library: Library,  # noqa: F811
    kind: str,
    how: str,
) -> None:
    before = start_from(library, kind)

    def cancel(jobs: PlanJobs, number: int) -> None:
        if how == "cancelled" and number == 2:
            jobs.cancel("demo")

    _, run = library.plan(ANSWER, *FAILED, tickets=[], during=cancel)
    assert run.status is (RunStatus.BLOCKED if how == "failed" else RunStatus.CANCELLED)
    assert state(library) != before
    assert discard(library).tickets == ()
    assert state(library) == before and not kept(library).exists()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("written", [1, 2, 3])
@pytest.mark.parametrize("again", [False, True])
def test_a_restart_after_each_write(
    library: Library,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    written: int,
    again: bool,
) -> None:
    before = start_from(library, kind)
    real, count = ui_spec.write_atomic, 1  # what is kept aside is the first write

    def stops(path: Path, text: str) -> None:
        nonlocal count
        if count == written:
            raise OSError("stopped")
        count += 1
        real(path, text)

    with monkeypatch.context() as patch:
        patch.setattr(ui_spec, "write_atomic", stops)
        library.plan(ANSWER, *FAILED, tickets=[])
    there = [kept(library).exists(), state(library)[1] != before[1], state(library)[0] != before[0]]
    assert there == [n <= written for n in (1, 2, 3)]
    assert edited(library) == ()
    if again:
        _, run = library.plan(*([] if written == 3 else [ANSWER]))
        assert run.status is RunStatus.DONE, run.reason
    discard(library)
    assert state(library) == before and not kept(library).exists()


# --- an edited UI.md ------------------------------------------------------------------------


@pytest.mark.parametrize("ticket_too", [False, True])
def test_an_edited_draft_is_named_before_it_goes(
    library: Library,  # noqa: F811
    ticket_too: bool,
) -> None:
    before = start_from(library, "own")
    library.plan(ANSWER)
    library.draft.write_bytes(library.draft.read_bytes() + b"\nMine.\n")
    names = ("UI.md",)
    if ticket_too:
        [path] = (library.workspace / "tickets").glob("T03-*.md")
        path.write_bytes(path.read_bytes() + b"\nMine.\n")
        names = ("T03", "UI.md")
    assert edited(library) == names
    there = snapshot(library.workspace)
    for old in ((), ("T03",), (*names, "T04")):
        with pytest.raises(TicketError, match=f"^{OLD}$"):
            discard(library, *old)
    assert snapshot(library.workspace) == there
    assert discard(library, *names).edited == names
    assert state(library) == before


def test_an_emptied_draft_has_nothing_to_lose(library: Library) -> None:  # noqa: F811
    library.plan(ANSWER)
    library.draft.write_bytes(b" \n")
    assert edited(library) == ()
    library.draft.unlink()
    assert edited(library) == ()
    discard(library)
    assert state(library) == NOTHING


# --- whose it is ----------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_a_draft_of_something_else_stays(library: Library, kind: str) -> None:  # noqa: F811
    before = start_from(library, kind)
    library.draft.write_bytes(b"Mine.\n")  # the user's, and not asked about here
    mine = state(library)
    assert edited(library) == ()
    discard(library)
    assert state(library) == mine and mine[1] == before[1]


def test_discarded_ones_never_come_back(library: Library) -> None:  # noqa: F811
    before = start_from(library, "own")
    second_feature(library)
    library.plan(ANSWER)
    discard(library)
    plan_second(library)
    discard(library, feature="F02")
    assert state(library) == before


@pytest.mark.parametrize("first", ["F01", "F02"])
def test_two_features_designed_one_after_the_other(
    library: Library,  # noqa: F811
    first: str,
) -> None:
    second_feature(library)
    library.plan(ANSWER, *FAILED, tickets=[])
    of_first = state(library)
    plan_second(library)
    of_second = state(library)
    discard(library, feature=first)
    assert state(library) == (of_second if first == "F01" else of_first)
    discard(library, feature="F02" if first == "F01" else "F01")
    assert state(library) == NOTHING and not kept(library).exists()


def test_after_an_approved_feature(library: Library) -> None:  # noqa: F811
    second_feature(library)
    library.plan(ANSWER)
    library.draft.write_bytes(library.draft.read_bytes().replace(b"A list.", b"My list."))
    library.plan()
    library.approve()
    approved = state(library)
    assert edited(library) == ()
    plan_second(library)
    discard(library, feature="F02")
    assert state(library) == approved


# --- without what was kept ------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        None,
        b"\xff",
        b"[]",
        b"{}",
        b'{"feature": "F01", "UI.md": "x"}',
        b'{"feature": "F01", "UI.md": 1, ".spoolhq/ui-spec.json": null}',
        b'{"feature": "F01", "UI.md": "\\ud800", ".spoolhq/ui-spec.json": null}',
    ],
)
def test_nothing_kept_or_a_damaged_file(
    library: Library,  # noqa: F811
    data: bytes | None,
) -> None:
    start_from(library, "own")
    library.plan(ANSWER)
    kept(library).unlink()
    if data is not None:
        kept(library).write_bytes(data)
    edit_brief(library, "Another text.")
    library.plan(ANSWER)  # the feature's own draft is never kept as the one before
    discard(library)
    assert state(library) == NOTHING and not kept(library).exists()


def test_the_first_state_outlives_files_removed_by_hand(library: Library) -> None:  # noqa: F811
    before = start_from(library, "own")
    library.plan(ANSWER)
    library.draft.unlink()
    (library.workspace / RECORD_FILE).unlink()
    library.plan(ANSWER)
    discard(library)
    assert state(library) == before


@pytest.mark.parametrize("record", [b"\xff", b"{"])
def test_a_damaged_record_is_no_obstacle(library: Library, record: bytes) -> None:  # noqa: F811
    second_feature(library)
    start_from(library, "own")
    library.draft.unlink()
    (library.workspace / RECORD_FILE).write_bytes(record)
    library.plan(ANSWER)
    discard(library, feature="F02")  # asks what F01 kept
    discard(library)
    assert state(library) == (None, None if record == b"\xff" else record)


def test_an_approved_draft_that_is_no_text_stays(library: Library) -> None:  # noqa: F811
    start_from(library, "own")
    library.draft.write_bytes(b"\xff")
    record = {"draft": "x", "approved": sha(b"\xff")}
    (library.workspace / RECORD_FILE).write_text(json.dumps(record), encoding="utf-8")
    there = state(library)
    _, run = library.plan(ANSWER)
    assert "cannot keep UI.md: it is not UTF-8 text" in (run.reason or "")
    assert state(library) == there and not kept(library).exists()


@pytest.mark.parametrize("name", [BEFORE_FILE, RECORD_FILE, UI_SPEC_FILE, ".spoolhq"])
def test_a_link_is_not_followed(library: Library, name: str) -> None:  # noqa: F811
    library.plan(ANSWER)
    path, outside = library.workspace / name, library.tmp / "outside"
    library.registry.close()  # Windows renames no folder with an open file in it
    path.rename(outside)
    try:
        path.symlink_to(outside, target_is_directory=outside.is_dir())
    except OSError:
        pytest.skip("links need extra rights here")
    edit_brief(library, "Another text.")
    there = snapshot(library.workspace, outside), outside.is_file() and outside.read_bytes()
    message = f"{name} is a link, which SpoolHQ doesn't follow. Remove it first"
    with pytest.raises(TicketError, match=f"^{message}$"):
        discard(library)
    assert (snapshot(library.workspace, outside), there[1]) == there
    runner, run = library.plan(ANSWER)
    assert runner.calls == [] and message in (run.reason or "")


# --- all or nothing -------------------------------------------------------------------------

STEPS = 8
"""Four files go, and two are moved aside and get their old text."""


@pytest.mark.parametrize("step", range(STEPS + 1))
def test_a_failure_changes_nothing(
    library: Library,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    step: int,
) -> None:
    before = start_from(library, "crlf")
    library.plan(ANSWER)
    there, count = snapshot(library.workspace), 0
    kind = type(library.draft)
    real = kind.replace

    def replace(path: Path, target: Path) -> Path:
        nonlocal count
        count += 1
        if count == step + 1:
            raise PermissionError("in use")
        return real(path, target)

    with monkeypatch.context() as patch:
        patch.setattr(kind, "replace", replace)
        if step < STEPS:
            with pytest.raises(TicketError, match="^cannot discard F01; nothing changed: in use$"):
                discard(library)
            assert snapshot(library.workspace) == there
        else:
            discard(library)
            assert count == STEPS
    if step < STEPS:
        discard(library)
    assert state(library) == before


# --- when what was kept goes ----------------------------------------------------------------


@pytest.mark.parametrize("place", ["library", "in_repository"])
@pytest.mark.parametrize("stuck", [False, True])
def test_after_an_approval(
    place: str,
    stuck: bool,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    at: Library = request.getfixturevalue(place)
    second_feature(at)
    at.plan(LATER, *FAILED, tickets=[], feature="F02")  # the older one, without tickets
    number = "T03" if place == "library" else "T02"
    _, run = at.plan(ANSWER, tickets=[planned(number, "readers", "fines")])
    assert run.status is RunStatus.DONE, run.reason
    assert kept(at).exists()
    kind = type(at.draft)
    real = kind.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if stuck and path == kept(at):
            raise PermissionError("in use")
        real(path, missing_ok=missing_ok)

    with monkeypatch.context() as patch:
        patch.setattr(kind, "unlink", unlink)
        at.approve()
    assert at.tickets()[number].meta.status == "ready"
    assert kept(at).exists() is stuck
    approved = state(at)
    discard(at, feature="F02")
    assert state(at) == approved and not kept(at).exists()


def plan_everything(at: Library) -> str:
    """The prompt of the design run for the whole product."""
    images = [{"file": image, "shows": "x", "unused": None} for image in IMAGES]
    built = [planned("T05", "loans", "reminders", ui_shell=True)]
    answer = design_answer(EXAMPLE, images)
    runner, run = at.plan(answer, tickets=built, feature=None, reads=IMAGES, spec=PRODUCT)
    assert run.status is RunStatus.DONE, run.reason
    return runner.calls[0][0]


@pytest.mark.parametrize("discarded", [True, False])
def test_the_whole_product_gets_no_decision_of_a_discarded_feature(
    library: Library,  # noqa: F811
    discarded: bool,
) -> None:
    library.plan(ANSWER, *FAILED, tickets=[])
    if discarded:
        discard(library)
    assert ("- fines: /fines" in plan_everything(library)) is not discarded
    assert not kept(library).exists()
    if not discarded:  # now it is the draft of the whole product
        whole = state(library)
        discard(library)
        assert state(library) == whole


def test_an_approval_of_nothing_keeps_it(library: Library) -> None:  # noqa: F811
    before = start_from(library, "own")
    library.plan(ANSWER, *FAILED, tickets=[])
    with pytest.raises(Exception, match="nothing to approve"):
        library.approve()
    discard(library)
    assert state(library) == before


# --- beside the rest ------------------------------------------------------------------------


def test_a_design_run_of_a_feature_that_is_gone_writes_nothing(
    library: Library,  # noqa: F811
) -> None:
    before = start_from(library, "own")

    def gone(_jobs: PlanJobs, _number: int) -> None:
        discard(library)  # by the CLI, which doesn't know of the daemon's work
        add_feature("demo", "Other", "x", projects_dir=library.projects, today=DAY)

    _, run = library.plan(ANSWER, tickets=[], during=gone)
    assert "F01 was discarded, and is another feature now" in (run.reason or "")
    assert state(library) == before and not kept(library).exists()


def test_without_a_ui_spec_nothing_is_touched(library: Library) -> None:  # noqa: F811
    settings = load_project("demo", projects_dir=library.projects)
    settings.context.ui_spec = False
    save_project(settings, projects_dir=library.projects)
    before = start_from(library, "own")
    _, run = library.plan()
    assert run.status is RunStatus.DONE, run.reason
    assert state(library) == before and not kept(library).exists()
    discard(library)
    assert state(library) == before

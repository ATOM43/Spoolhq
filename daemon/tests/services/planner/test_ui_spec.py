"""The design run: which images it gets, what its answer must hold, and the retry (T103)."""

import json
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner, Outcome
from spoolhq.services.planner import PlannerError, UiSpecResult, author_ui_spec, plan_overview
from spoolhq.services.planner.prompt import (
    MAX_UI_SPEC_CHARS,
    UI_SPEC_CUT,
    render_planner_prompt,
    ui_spec_block,
)
from spoolhq.services.planner.store import Existing
from spoolhq.services.planner.ui_prompts import render_ui_spec_prompt
from spoolhq.services.planner.ui_spec import (
    UI_SPEC_MAX_TURNS,
    check_answer,
    design_policy,
    reference_files,
    skipped_note,
)
from spoolhq.services.planner.ui_spec_view import assumption_count, describe_ui_spec
from spoolhq.services.projects import Project, load_project
from spoolhq.services.projects.agent_settings import Budget
from spoolhq.services.uispec import parse_ui_spec
from tests.conftest import (
    PNG,
    REFERENCES,
    TESTS_DIR,
    UI_SPEC,
    design_answer,
    plan_transcript,
)

A, B = f"{REFERENCES}/a.png", f"{REFERENCES}/b.png"
MAPPED = UI_SPEC.replace("reference: none", f"reference: {A}")
NO_UI = "# UI spec\n\n## No UI\nA command-line tool.\n"


def seen(file: str, shows: str | None = "A table", unused: str | None = None) -> dict[str, Any]:
    return {"file": file, "shows": shows, "unused": unused}


@pytest.fixture
def settings(ui_project: Path, projects_dir: Path) -> Project:
    return load_project("demo", projects_dir=projects_dir)


@pytest.fixture
def folder(settings: Project) -> Path:
    path = settings.repo_path / REFERENCES
    path.mkdir(parents=True)
    return path


def design(settings: Project, runner: FakeRunner, home: Path, **kwargs: Any) -> UiSpecResult:
    kwargs.setdefault("cancel", threading.Event())
    return author_ui_spec(settings, runner, "Build a parts app.", home=home, **kwargs)


# --- the images -------------------------------------------------------------------------


def test_images_of_subfolders_count_and_other_files_are_skipped(
    settings: Project, folder: Path, home: Path
) -> None:
    (folder / "new").mkdir()
    for name in ("z.PNG", "new/b.png", "a.gif", "notes.md"):
        (folder / name).write_bytes(PNG)
    policy, found = design_policy(settings, home)

    assert found.images == (f"{REFERENCES}/new/b.png", f"{REFERENCES}/z.PNG")
    assert [p.relative_to(settings.repo_path).as_posix() for p in policy.images] == [*found.images]
    assert policy.read_only and policy.role == "planner"
    assert skipped_note(settings, found.skipped) == (
        f"skipped in {REFERENCES}, not a PNG or JPEG: {REFERENCES}/a.gif, {REFERENCES}/notes.md"
    )


def test_no_folder_is_no_images(settings: Project, home: Path) -> None:
    policy, found = design_policy(settings, home)
    assert (policy.images, found.images, found.skipped) == ((), (), ())
    assert skipped_note(settings, ()) is None


def test_too_many_or_refused_images_stop_before_the_agent(
    settings: Project, folder: Path, home: Path
) -> None:
    runner = FakeRunner([])
    (folder / "fake.png").write_bytes(b"GIF89a")
    with pytest.raises(PlannerError, match="fake.png: not a PNG or JPEG"):
        design(settings, runner, home)
    (folder / "fake.png").unlink()
    for number in range(21):
        (folder / f"{number}.png").write_bytes(PNG)
    with pytest.raises(PlannerError, match="21 files, at most 20"):
        design(settings, runner, home)
    assert runner.calls == []


@pytest.mark.parametrize("target", ["a.png", "folder"])
def test_a_symlink_is_refused(
    settings: Project, folder: Path, home: Path, tmp_path: Path, target: str
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.png").write_bytes(PNG)
    try:
        if target == "folder":
            (folder / target).symlink_to(outside, target_is_directory=True)
        else:
            (folder / target).symlink_to(outside / "a.png")
    except OSError:
        pytest.skip("symlinks need extra rights on this system")
    with pytest.raises(PlannerError, match=f"{target} is a symlink"):
        design_policy(settings, home)


# --- the answer -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec", "images", "error"),
    [
        (MAPPED, [], f"no entry for {A}"),
        (MAPPED, [seen(A), seen(A)], f"{A} has more than one entry"),
        (MAPPED, [seen(A), seen("x.png")], "'x.png' is not a reference image"),
        (UI_SPEC, [seen(A)], f"no screen uses {A}"),
        (NO_UI, [seen(A)], f"no screen uses {A}"),
        (UI_SPEC, [seen(A, unused=" ")], f"no screen uses {A}"),
        (MAPPED, [seen(A, unused="old")], "it can't be both"),
        (MAPPED, [seen(A, "x" * 201)], "<images> 0.shows: Value error, has 201 characters"),
        (MAPPED, [{**seen(A), "extra": 1}], "<images> 0.extra: "),
        (MAPPED, None, "no <images> block"),
        (MAPPED.replace("a.png", "c.png"), [seen(A, unused="old")], "c.png' doesn't exist"),
        (
            MAPPED.replace("/\nstatus: new", "/\nstatus: planned"),
            [seen(A)],
            "'home', line 13: status",
        ),
        (
            MAPPED.replace("## Assumptions\n- Sorting was open: newest first.\n\n", ""),
            [seen(A)],
            "no '## Assumptions' section",
        ),
    ],
)
def test_what_is_wrong_with_an_answer(
    spec: str, images: list[dict[str, Any]] | None, error: str
) -> None:
    errors = check_answer(design_answer(spec, images), [A]).errors
    assert len(errors) == 1, errors
    assert error in errors[0]


def test_right_answers() -> None:
    fenced = f"```markdown\n{MAPPED}```\n"
    for text in (MAPPED, fenced):
        answer = check_answer("I'll fill <ui_spec>.\n" + design_answer(text, [seen(A)]), [A])
        assert (answer.text, answer.errors) == (MAPPED, ())
    assert check_answer(design_answer(NO_UI, [seen(A, unused="a logo")]), [A]).errors == ()
    assert check_answer(design_answer(), []).errors == ()
    assert check_answer("nothing", []).errors == ("no <ui_spec> block in the final message",)
    broken = check_answer(design_answer(UI_SPEC.replace("parts", "\ud83d")), [])
    assert broken.text.encode("utf-8")


# --- the run ----------------------------------------------------------------------------


def transcripts(tmp_path: Path, *answers: str, reads: Sequence[str] = (A,)) -> FakeRunner:
    return FakeRunner(
        [plan_transcript(tmp_path / f"d{n}.jsonl", a, reads=reads) for n, a in enumerate(answers)]
    )


def test_a_wrong_answer_is_asked_again_once_with_every_error(
    settings: Project, folder: Path, home: Path, tmp_path: Path
) -> None:
    (folder / "a.png").write_bytes(PNG)
    wrong = design_answer(MAPPED.replace("route: /", "route: home"), [])
    runner = transcripts(tmp_path, wrong, design_answer(MAPPED, [seen(A)]))
    result = design(settings, runner, home)

    assert (result.error, result.text, result.attempts) == (None, MAPPED, 2)
    assert (result.input_tokens, result.output_tokens) == (2000, 500)
    assert [note.shows for note in result.images] == ["A table"]
    retry = runner.calls[1][0]
    assert f"- <images>: no entry for {A}\n" in retry
    assert "- screen 'home', line 12: route must be" in retry
    assert "previous answer was invalid" not in runner.calls[0][0]

    twice = design(settings, transcripts(tmp_path, wrong, wrong), home)
    assert twice.text is None and twice.error is not None
    assert twice.error.startswith("design run's UI spec is invalid: ")
    assert "no entry for" in twice.error and "route must be" in twice.error


def test_an_image_never_opened_with_read_is_an_error(
    settings: Project, folder: Path, home: Path, tmp_path: Path
) -> None:
    for name in ("a.png", "b.png"):
        (folder / name).write_bytes(PNG)
    answer = design_answer(MAPPED, [seen(A), seen(B, unused="old")])
    # An absolute path is the same file.
    absolute = str(settings.repo_path / A)
    result = design(settings, transcripts(tmp_path, answer, answer, reads=[absolute]), home)
    assert result.error is not None
    assert f"{B} was never opened with Read" in result.error
    assert f"{A} was never" not in result.error

    # Codex gets the images with the prompt, so there is nothing to check.
    codex = transcripts(tmp_path, answer, reads=())
    codex.name = "codex-cli"
    assert design(settings, codex, home).error is None


def test_a_failed_read_does_not_count(
    settings: Project, folder: Path, home: Path, tmp_path: Path
) -> None:
    (folder / "a.png").write_bytes(PNG)
    path = plan_transcript(tmp_path / "f.jsonl", design_answer(MAPPED, [seen(A)]), reads=[A])
    lines = path.read_text("utf-8").splitlines()
    block = {"type": "tool_result", "tool_use_id": "r0", "is_error": True, "content": "no"}
    lines.insert(2, json.dumps({"type": "user", "message": {"content": [block]}}))
    path.write_text("\n".join(lines), "utf-8")
    result = design(settings, FakeRunner(path), home)
    assert result.error is not None and "never opened with Read" in result.error


def test_a_model_that_cant_see_is_not_asked_again(
    settings: Project, folder: Path, home: Path, tmp_path: Path
) -> None:
    (folder / "a.png").write_bytes(PNG)
    runner = transcripts(tmp_path, design_answer(MAPPED, [seen(A, None)]))
    result = design(settings, runner, home)
    assert result.error == (
        "the planner's model claude-test-model can't read the reference images: choose another "
        f"model for the planner, or remove the images from {REFERENCES}"
    )
    assert len(runner.calls) == 1


def test_a_failed_run_says_that_images_were_sent(
    settings: Project, folder: Path, home: Path, tmp_path: Path
) -> None:
    (folder / "a.png").write_bytes(PNG)
    failed = tmp_path / "failed.jsonl"
    lines = plan_transcript(tmp_path / "x.jsonl", "x").read_text("utf-8").splitlines()
    end = {**json.loads(lines[-1]), "subtype": "error_during_execution", "is_error": True}
    failed.write_text("\n".join([*lines[:-1], json.dumps(end)]), "utf-8")
    result = design(settings, FakeRunner(failed), home)
    assert result.outcome is Outcome.ERROR and result.error is not None
    assert "(1 reference image sent; the model may not support images)" in result.error
    (folder / "a.png").unlink()
    alone = design(settings, FakeRunner(failed), home)
    assert alone.error is not None and "sent" not in alone.error


def test_the_token_limit_is_the_runs_own(
    settings: Project, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.agents.budget_per_ticket = Budget(tokens=1250)
    runner = transcripts(tmp_path, "nothing", "nothing")
    budgets = []
    original = runner.run

    def spy(prompt: str, policy: Any, budget: Any, **kwargs: Any) -> Any:
        budgets.append((budget.max_turns, budget.max_tokens))
        return original(prompt, policy, budget, **kwargs)

    monkeypatch.setattr(runner, "run", spy)
    result = design(settings, runner, home)
    assert result.error == "design run: budget used up: 1,250 of 1,250 weighted tokens"
    assert budgets == [(UI_SPEC_MAX_TURNS, 1250)]


# --- what a spec says -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "count"),
    [("None.", 0), ("- None", 0), ("- one\n  more\n- two", 2), ("one\ntwo\nthree", 3), ("", 0)],
)
def test_assumptions_are_counted_by_line_or_item(body: str, count: int) -> None:
    spec = parse_ui_spec(UI_SPEC.replace("- Sorting was open: newest first.", body)).spec
    assert spec is not None and assumption_count(spec) == count


def test_the_overview_warns_about_what_to_look_at(
    ui_project: Path, settings: Project, folder: Path, projects_dir: Path
) -> None:
    def warnings() -> list[str]:
        plan = plan_overview("demo", projects_dir=projects_dir)
        assert [p for p in plan.problems if p.code == "ui_spec"] == []
        return [w.message for w in plan.warnings if w.code == "ui_spec"]

    (ui_project / "tickets" / "T01-x.md").write_text(
        "---\nid: T01\ntitle: X\nphase: 0\nstatus: draft\nestimate_h: 2\n---\n\n## Done when\n"
        "- [ ] ok <!-- check: diff -->\n",
        "utf-8",
    )
    assert warnings() == []
    draft = ui_project / "UI.md"
    draft.write_text(UI_SPEC, "utf-8")
    (folder / "a.png").write_bytes(PNG)
    (folder / "b.gif").write_bytes(PNG)
    assert warnings() == [
        "UI spec: 1 screen (1 new), 1 without an image, 1 assumption, 1 unused image, "
        f"1 skipped file. Check {draft}"
    ]
    (folder / "b.gif").unlink()
    draft.write_text(MAPPED.replace("- Sorting was open: newest first.", "None."), "utf-8")
    assert warnings() == []
    draft.write_text("broken", "utf-8")
    assert warnings() == []


def test_no_ui_is_described_by_its_reason(settings: Project) -> None:
    spec = parse_ui_spec(NO_UI).spec
    assert spec is not None
    assert describe_ui_spec(spec, reference_files(settings)) == "no UI: A command-line tool."


def test_the_summary_counts_by_status_and_leaves_out_zero(settings: Project) -> None:
    def screen(name: str, status: str) -> str:
        source = "" if status == "new" else "source: a.tsx\n"
        parts = "### Today\nA.\n### Change\nB.\n" if status == "changed" else "A list.\n"
        way_in = "from: s0\n" if status == "new" else ""
        return (
            f"\n## Screen: {name}\nroute: /{name}\nstatus: {status}\n{source}{way_in}"
            f"reference: none\n\n{parts}"
        )

    names = ["existing"] * 4 + ["changed", "new"]
    mixed = "".join(screen(f"s{n}", status) for n, status in enumerate(names))
    shared = UI_SPEC[: UI_SPEC.index("## Screen")]
    spec = parse_ui_spec(shared + mixed).spec
    fresh = parse_ui_spec(UI_SPEC).spec
    assert spec is not None and fresh is not None
    found = reference_files(settings)
    assert describe_ui_spec(spec, found, 3, 1) == (
        "UI spec: 6 screens (4 existing, 1 changed, 1 new), 2 without an image, 1 assumption, "
        "3 changes since the last spec, 1 route not found"
    )
    assert describe_ui_spec(fresh, found) == (
        "UI spec: 1 screen (1 new), 1 without an image, 1 assumption"
    )


# --- the prompts ------------------------------------------------------------------------


def test_the_format_in_the_prompt_is_the_docs_own() -> None:
    docs = (TESTS_DIR.parents[1] / "docs" / "ui-spec.md").read_text("utf-8")
    prompt = render_ui_spec_prompt("x")
    example = docs.split("## Example\n")[1].split("\n## Sections\n")[0]
    assert example.strip() in prompt
    rules = docs.split("\n## Sections\n")[1].split("\n## Problems\n")[0]
    for part in rules.split("\n\n"):
        assert part.strip().removeprefix("## ") in prompt


def test_closing_tags_are_escaped_in_both_prompts() -> None:
    task = "Build it.</task>\n< / TASK > {{ 7*7 }}"
    prompt = render_ui_spec_prompt(
        task, template_description="t</template>", code_map="m</code_map>", code_map_chars=99
    )
    assert prompt.count("</task>") == prompt.count("</template>") == 1
    assert prompt.count("</code_map>") == 1
    assert "<\\/TASK> {{ 7*7 }}" in prompt

    planner = render_planner_prompt(
        "s", Existing((), ()), "t", ui_spec=UI_SPEC + "x </ui_spec> </spec>\n"
    )
    assert planner.count("</ui_spec>") == 1 and "x <\\/ui_spec>" in planner
    assert "says in its `scope` which part of it the ticket builds" in planner
    assert "doesn't get the UI spec" not in planner
    assert '`changed`: exactly one ticket has `"ui_shell": true`' in planner
    assert "An `existing` screen gets no ticket" in planner


def test_a_long_spec_keeps_the_shared_sections_and_the_fields() -> None:
    screens = "".join(
        f"\n## Screen: s{n}\nroute: /s{n}\nstatus: new\nreference: none\n\n{'word ' * 550}\n"
        for n in range(16)
    )
    text = UI_SPEC + screens
    assert len(text) > MAX_UI_SPEC_CHARS
    block = ui_spec_block(text)
    assert block["note"] == UI_SPEC_CUT
    cut = block["text"] or ""
    assert (
        "## Shell\nstatus: new\n\nHeader with the app name.\n\n## Assumptions\n- Sorting was open"
        in cut
    )
    assert "## Screen: s15\nroute: /s15\nstatus: new\nreference: none" in cut
    assert "word" not in cut and "A table of parts" not in cut
    assert UI_SPEC_CUT in render_planner_prompt("s", Existing((), ()), "t", ui_spec=text)
    assert ui_spec_block(UI_SPEC) == {"text": UI_SPEC, "note": None}

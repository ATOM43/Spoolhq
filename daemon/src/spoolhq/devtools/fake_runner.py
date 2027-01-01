"""The fake runner's development scenarios: recorded transcripts in ``scenarios/``.

Implementer transcripts write ``backend/tests/test_spoolhq_fake.py`` (the built-in
template's layout) through ``FakeRunner``'s worktree check, so the project's real gates
run on a real change: the failing version fails the test gate. Reviewer transcripts get
their review's items from the prompt's "Done when" list, so they fit any ticket. The
planner always returns the same three-ticket plan, after a design run that finds no UI
(so a dev project with reference images can't plan); asked to draft tickets, it returns one
draft built from the request, or two linked drafts when the request says "split". An empty
project gets the first built-in template; ``stack`` does that slowly enough to watch, and
``new-stack`` answers that none fits and sets up a small Python project. Only
``ui-spec`` gets a real UI spec and a plan with screens, slowly enough to watch the planning
panel; its history page doesn't wait for the app's shell, so code adds that. Asked to describe
a project, the planner names its top folders as features, slowly in ``long-description``, whose
40 texts have to be shortened.
"""

import json
import re
from functools import partial
from pathlib import Path
from typing import Any

from spoolhq.services.agents import FakeRunner
from spoolhq.services.agents.fake import Render
from spoolhq.services.runloop import Agents
from spoolhq.services.templates import builtin_names

SCENARIOS_DIR = Path(__file__).parent / "scenarios"
DELAY_S = 0.5
"""Between transcript messages, so the Run tab plays the run live."""

SCENARIOS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # name: (implementer transcripts, reviewer transcripts), each replayed in turn.
    "happy": (("implement.jsonl",), ("review-approve.jsonl",)),
    "gate-retry": (("implement-failing.jsonl", "implement.jsonl"), ("review-approve.jsonl",)),
    "review-changes": (
        ("implement.jsonl", "implement-again.jsonl"),
        ("review-changes.jsonl", "review-approve.jsonl"),
    ),
    "blocked": (("implement-failing.jsonl",), ("review-approve.jsonl",)),
    "plan": (("implement.jsonl",), ("review-approve.jsonl",)),
    "ticket-draft": (("implement.jsonl",), ("review-approve.jsonl",)),
    "ui-spec": (("implement.jsonl",), ("review-approve.jsonl",)),
    "stack": (("implement.jsonl",), ("review-approve.jsonl",)),
    "new-stack": (("implement-setup.jsonl", "implement-again.jsonl"), ("review-approve.jsonl",)),
    "long-description": (("implement.jsonl",), ("review-approve.jsonl",)),
}

SLOW = ("ui-spec", "stack", "long-description")
"""Where the planner takes long enough to watch and to cancel."""

_DONE_WHEN = re.compile(r"<done_when>(.*?)</done_when>", re.DOTALL)
_ITEM = re.compile(r"^(\d+)\. .*(?:\n(?!\d+\. ).*)*", re.MULTILINE)
_ONE_NOT_MET = "@@ITEMS_ONE_NOT_MET@@"
_FAKE_TEST = "backend/tests/test_spoolhq_fake.py"
"""The one file the implementer transcripts change."""
_GATE_CHECKED = "(checked by the gates:"
_REQUEST = re.compile(r"<request>\n(`{3,})\n(.*?)\n\1\n</request>", re.DOTALL)
_SPLIT = re.compile(r"\bsplit\b", re.IGNORECASE)


def fill_review(prompt: str, transcript: str) -> str:
    """Puts one result per "Done when" item of ``prompt`` into ``transcript``'s
    ``@@ITEMS@@``, all met. ``@@ITEMS_ONE_NOT_MET@@`` instead leaves the first item the
    gates don't check not met (or the first item if they check all)."""
    block = _DONE_WHEN.search(prompt)
    items = list(_ITEM.finditer(block.group(1))) if block else []
    unmet = None
    if _ONE_NOT_MET in transcript and items:
        unmet = next((n for n, item in enumerate(items) if _GATE_CHECKED not in item[0]), 0)
    results = [
        {
            "index": int(item[1]),
            "result": "not_met" if n == unmet else "met",
            "evidence": [{"file": _FAKE_TEST, "location": "test_fake_runner"}],
            "reason": "the fake runner wants one more test" if n == unmet else "looks done",
        }
        for n, item in enumerate(items)
    ]
    # The items sit inside a JSON string in the transcript, so they are escaped once more.
    filled = json.dumps(json.dumps(results))[1:-1]
    return transcript.replace(_ONE_NOT_MET, filled).replace("@@ITEMS@@", filled)


_NO_UI = "<ui_spec>\n# UI spec\n\n## No UI\nThe fake runner designs nothing.\n</ui_spec>"


_STACK = "<stack>{}</stack>"


_NEW_STACK = {
    "template": None,
    "reason": "The fake runner says that no template fits.",
    "stack": {
        "summary": "A small Python project, tested with pytest and checked with ruff",
        "languages": ["python"],
        "dependencies": {"python": ["pytest", "ruff"]},
    },
}


def fill_drafts(prompt: str, transcript: str, choice: dict[str, Any] | None = None) -> str:
    """The plan transcript for a planning prompt, ending with ``No UI`` for the design
    run's and with the first built-in template (or ``choice``) for a stack choice; for a
    drafting prompt, the draft transcript with one draft from the request, or two (D2 after
    D1) if it says "split"."""
    found = _REQUEST.search(prompt)
    if found is None and ("\n<task>\n" in prompt or "\n<templates>\n" in prompt):
        choice = choice or {
            "template": builtin_names()[0],
            "reason": "The fake runner takes the first one.",
        }
        answer = _NO_UI if "\n<task>\n" in prompt else _STACK.format(json.dumps(choice))
        lines = [json.loads(line) for line in transcript.splitlines()]
        lines[-1]["result"] = answer
        return "\n".join(json.dumps(line) for line in lines)
    if found is None:
        return transcript
    request = " ".join(found[2].split())
    title = request[:60].rstrip() or "Drafted ticket"
    first = {
        "ref": "D1",
        "title": title,
        "scope": [request],
        "done_when": ["The change works as the request asks"],
        "depends_on": [],
        "estimate_h": 2,
        "review_required": False,
        "phase": 0,
    }
    drafts = [first]
    if _SPLIT.search(request):
        first.update(title=f"{title[:52]} (part 1)", estimate_h=3)
        second = {**first, "ref": "D2", "title": f"{title[:52]} (part 2)", "depends_on": ["D1"]}
        drafts.append({**second, "estimate_h": 2.5})
    text = (SCENARIOS_DIR / "ticket-draft.jsonl").read_text(encoding="utf-8")
    # The drafts sit inside a JSON string in the transcript, so they are escaped once more.
    return text.replace("@@DRAFTS@@", json.dumps(json.dumps({"drafts": drafts}))[1:-1])


_FOLDERS = re.compile(r"<folders>\n(`{3,})\n(.*?)\n\1\n", re.DOTALL)
_LONG = (
    "The fake runner writes a long text here, and its first sentence stays. "
    + "Then it goes on with details that there is no room for. " * 7
).strip()


def fill_description(prompt: str, transcript: str, *, long: bool, other: Render) -> str:
    """``transcript`` with a description as its answer, for that prompt; ``other``'s for the rest.
    The features name the project's top folders, the only paths that the prompt has for sure: a
    project with its code in the root alone gets an answer that can't be used."""
    if "`<description>…</description>`" not in prompt:
        return other(prompt, transcript)
    found = _FOLDERS.search(prompt)
    folders = found[2].splitlines() if found else ["src"]
    count = 40 if long else len(folders[:40])
    answer = {
        "summary": "A project that the fake runner describes without reading it.",
        "features": [
            {
                "name": f"Feature {n + 1} in {folders[n % len(folders)]}",
                "what": _LONG if long else "It is there. The fake runner says no more.",
                "files": [folders[n % len(folders)]],
            }
            for n in range(count)
        ],
        "structure": [{"path": folder, "what": "A folder"} for folder in folders[:20]],
        "data": "Nothing that the fake runner knows of.",
        "outside": [],
        "unconfirmed": [
            {
                "claim": "It <b>sends</b> an email every morning",
                "source": "README.md",
                "why": "The fake runner found no code for it",
            }
        ],
    }
    lines = [json.loads(line) for line in transcript.splitlines()]
    lines[-1]["result"] = f"<description>{json.dumps(answer)}</description>"
    return "\n".join(json.dumps(line) for line in lines)


_NEXT_ID = re.compile(r"^New tickets take ids from T(\d+) upward", re.MULTILINE)
_KEPT_SHELL = re.compile(r"^status: (?!done;).*; ui_shell: true$", re.MULTILINE)
_TICKET_ID = re.compile(r"\bT(\d+)\b")


def fill_ui_spec(prompt: str, transcript: str) -> str:
    """Like ``fill_drafts``, but the design run answers with a UI spec of two new screens, and
    the plan builds them. Its ids start at the next free one, and it leaves the app's shell
    to a kept ticket that builds it, so a second plan works too."""
    if "\n<task>\n" in prompt and _REQUEST.search(prompt) is None:
        return (SCENARIOS_DIR / "design.jsonl").read_text(encoding="utf-8")
    if (first := _NEXT_ID.search(prompt)) is None:
        return fill_drafts(prompt, transcript)
    text = (SCENARIOS_DIR / "plan-ui.jsonl").read_text(encoding="utf-8")
    text = text.replace("@@UI_SHELL@@", "false" if _KEPT_SHELL.search(prompt) else "true")
    return _TICKET_ID.sub(lambda i: f"T{int(i[1]) + int(first[1]) - 1:02}", text)


def dev_agents(scenario: str, *, delay_s: float = DELAY_S) -> Agents:
    """Fake runners for every role with ``scenario``'s transcripts; KeyError if unknown."""
    implementer, reviewer = SCENARIOS[scenario]

    def runner(names: tuple[str, ...], *, review: bool = False) -> FakeRunner:
        return FakeRunner(
            [SCENARIOS_DIR / name for name in names],
            delay_s=delay_s,
            cycle=True,
            render=fill_review if review else None,
        )

    renders: dict[str, Render] = {
        "ui-spec": fill_ui_spec,
        "new-stack": partial(fill_drafts, choice=_NEW_STACK),
    }
    return Agents(
        implementer=runner(implementer),
        reviewer=runner(reviewer, review=True),
        planner=FakeRunner(
            SCENARIOS_DIR / "plan.jsonl",
            # Slow enough to watch the planning panel, and to cancel it.
            delay_s=delay_s * 3 if scenario in SLOW else delay_s,
            cycle=True,
            render=partial(
                fill_description,
                long=scenario == "long-description",
                other=renders.get(scenario, fill_drafts),
            ),
        ),
    )

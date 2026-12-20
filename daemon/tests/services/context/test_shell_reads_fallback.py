"""A prompt template renders without ``shell_reads`` (T99 follow-up).

A daemon running from the source tree keeps its Python in memory but reads templates from
disk at each render; when the templates gained ``shell_reads`` before it restarted, every
review failed with "undefined variable 'shell_reads'". Missing, it means Claude's wording.
"""

import pytest

from spoolhq.services.context import render_template

CLAUDE = "You can read files (Read, Glob, Grep)"


def _minimal(name: str) -> dict[str, object]:
    """Each template's variables as its older caller passed them: no ``shell_reads``."""
    common: dict[str, object] = {"previous_errors": None, "code_map": None, "test_item": "`t`"}
    if name == "reviewer.md.j2":
        return {
            "items": [{"index": 1, "text": "x", "gate": None}],
            "previous_errors": None,
            "ticket": {"id": "T1", "title": "t", "body": "b"},
            "gates": [],
            "changed_files": [],
            "diff": "",
        }
    if name == "planner.md.j2":
        return {
            **common,
            "spec": "s",
            "template": None,
            "kept": [],
            "reusable": [],
            "next_id": "T01",
            "evidence": None,
            "gates": [],
        }
    return {
        **common,
        "request": "r",
        "spec": None,
        "tickets": [],
        "phase": 0,
        "previous_error": None,
    }


@pytest.mark.parametrize("name", ["reviewer.md.j2", "planner.md.j2", "ticket-draft.md.j2"])
def test_a_template_renders_without_shell_reads(name: str) -> None:
    text, _ = render_template(name, _minimal(name))
    assert CLAUDE in text

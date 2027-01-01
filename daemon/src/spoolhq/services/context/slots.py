"""The implementer prompt's context: what fills the room the ticket leaves, and in what order."""

from collections.abc import Callable

from spoolhq.services.context.budget import (
    CLAUDE_MD_CAP,
    DECISIONS_CAP,
    PROGRESS_CAP,
    Trimmed,
    keep_connected,
    keep_head,
    keep_newest_entries,
    newest_entries,
    newest_lines,
    select_spec,
)
from spoolhq.services.context.model import ContextInputs
from spoolhq.services.notes import ROOT

Trimmer = Callable[[str, int, set[str]], Trimmed]


def _decisions_trimmer(text: str, room: int, _: set[str]) -> Trimmed:
    return keep_newest_entries(text, room, cap=DECISIONS_CAP)


def _spec_trimmer(text: str, room: int, ticket_words: set[str]) -> Trimmed:
    return select_spec(text, room, ticket_words=ticket_words)


def context_slots(inputs: ContextInputs) -> tuple[tuple[str, str, Trimmer], ...]:
    """(variable and tag name, label in cut notes, trimmer) in the order they are filled;
    the code map comes last, within ``code_map_chars``."""
    home, cap = inputs.repo_docs.home, inputs.code_map_chars
    own: list[tuple[str, str, Trimmer]] = []
    if home.own:
        own = [("repo_decisions", ROOT.decisions, _decisions_trimmer)]
    return (
        ("claude_md", "CLAUDE.md", lambda text, room, _: keep_head(text, room, cap=CLAUDE_MD_CAP)),
        ("feature", "feature brief", _spec_trimmer),
        ("spec", "CONTEXT.md", _spec_trimmer),
        (
            "progress_log",
            home.progress,
            lambda text, room, _: keep_newest_entries(text, room, cap=PROGRESS_CAP),
        ),
        ("decisions", home.decisions, _decisions_trimmer),
        *own,
        ("code_map", "code map", lambda text, room, _: keep_connected(text, room, cap=cap)),
    )


def slot_sources(inputs: ContextInputs) -> dict[str, str | None]:
    docs = inputs.repo_docs
    progress, decisions, repo = docs.progress_md, docs.decisions_md, docs.repo_decisions_md
    return {
        "claude_md": docs.claude_md,
        "feature": inputs.feature,
        "spec": inputs.spec,
        "progress_log": newest_entries(progress, inputs.progress_entries) if progress else progress,
        "decisions": (
            newest_lines(decisions, inputs.decisions_lines)
            if decisions and not docs.decisions_selected
            else decisions
        ),
        "repo_decisions": newest_lines(repo, inputs.decisions_lines) if repo else repo,
        "code_map": inputs.code_map if inputs.code_map_chars else None,
    }

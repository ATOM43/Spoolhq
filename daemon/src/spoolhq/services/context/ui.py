"""The ``ui_spec`` variable of the implementer's and the reviewer's prompts."""

from collections.abc import Collection
from typing import Any

from spoolhq.core.prompt_text import escape_closing_tag
from spoolhq.services.context.model import UiView

UI_TAG = "ui_spec"


def ui_block(ui: UiView | None, shown: Collection[str] | None = None) -> dict[str, Any] | None:
    """The shared sections and the screens whose file is in ``shown`` (all by default), a
    note that names the files of the others, and the other tickets; escaped."""
    if ui is None:
        return None

    def esc(text: str) -> str:
        return escape_closing_tag(text, UI_TAG)

    kept = [text for file, text in ui.screens if shown is None or file in shown]
    left = [file for file, _ in ui.screens if shown is not None and file not in shown]
    note = f"[trimmed: left out whole screens; read them in {', '.join(left)}]" if left else None
    return {
        "text": esc("\n\n".join(part.strip("\r\n") for part in (ui.shared, *kept))),
        "note": note,
        "others": [
            {"id": esc(t.id), "title": esc(" ".join(t.title.split())), "status": esc(t.status)}
            for t in ui.others
        ],
    }

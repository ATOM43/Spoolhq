"""Putting untrusted text into a prompt, shared by ``services/context`` and
``services/agents``, which may not import each other."""

import re


def escape_closing_tag(text: str, tag: str) -> str:
    """Escape every ``</tag>`` (any case, with or without spaces) as ``<\\/tag>``."""
    pattern = re.compile(rf"<\s*/\s*({re.escape(tag)})\s*>", re.IGNORECASE)
    return pattern.sub(lambda match: f"<\\/{match.group(1)}>", text)

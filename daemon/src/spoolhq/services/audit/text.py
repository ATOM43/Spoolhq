"""Lines of a file for the secret scan, and a text without what the scan finds in it."""

from spoolhq.services.gates import FileChange, find_secrets, redact


def numbered(content: bytes) -> tuple[tuple[int, str], ...]:
    text = content.decode("utf-8", "replace")
    return tuple((at, line.rstrip("\r")) for at, line in enumerate(text.split("\n"), 1))


def without_secrets(text: str) -> str:
    """``text`` of the user without what the scan finds in it."""
    text, before = redact(text), None
    while text != before:  # the scan names one secret per line
        before = text
        change = FileChange("", None, added=numbered(text.encode("utf-8", "replace")))
        for secret in find_secrets([change], ()):
            text = text.replace(secret.value, "[redacted]")
    return text

"""The secret scan over every line of the code.

A value is only compared in memory (``Look.secrets``). Nothing here puts one into a finding.
"""

from spoolhq.services.audit.look import Look, Measured
from spoolhq.services.audit.model import finding
from spoolhq.services.gates import FileChange, find_secrets

LISTED_LINES = 5


def _numbered(content: bytes) -> tuple[tuple[int, str], ...]:
    text = content.decode("utf-8", "replace")
    return tuple((at, line.rstrip("\r")) for at, line in enumerate(text.split("\n"), 1))


def _lines(lines: list[int]) -> str:
    listed = ", ".join(map(str, lines[:LISTED_LINES]))
    more = f" and {len(lines) - LISTED_LINES} more" if len(lines) > LISTED_LINES else ""
    return f"{'line' if len(lines) == 1 else 'lines'} {listed}{more}"


def measure_secrets(look: Look) -> Measured:
    """One finding per file and pattern; the number of allowed ones is a number."""
    groups: dict[tuple[str, str], list[int]] = {}
    allowed = 0
    changes = (FileChange(f.path, None, added=_numbered(data)) for f, data in look.read())
    for secret in find_secrets(changes, look.settings.gates.secret_scan_allow):
        look.secrets.add(secret.value)
        if secret.allowed:
            allowed += 1
        else:
            groups.setdefault((secret.path, secret.name), []).append(secret.line)
    found = [
        finding(
            "secret",
            path,
            name,
            f"Possible secret ({name}) in {_lines(lines)}",
            number=len(lines),
            line=lines[0],
        )
        for (path, name), lines in groups.items()
    ]
    return Measured(found, {"secrets": sum(map(len, groups.values())), "allowed": allowed})

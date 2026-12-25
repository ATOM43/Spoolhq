"""What a spec says about the existing code, against the files the caller found."""

from collections.abc import Collection

from spoolhq.services.uispec.model import Problem, UiSpec, problem, quote

PARAMETER_STARTS = (":", "[", "{", "<", "*", "$")
"""How frameworks write a parameter: ``:id``, ``[id]``, ``{id}``, ``<id>``, ``*``, ``$id``."""


def check_sources(spec: UiSpec, files: Collection[str]) -> list[Problem]:
    """The shell's and the screens' source files that are not among ``files``, the
    repository's tracked files. Sorted by line."""
    existing = set(files)
    by_folded = {file.casefold(): file for file in sorted(existing)}
    claims = [("Shell", source) for source in (spec.shell.sources if spec.shell else ())]
    claims += [(f"screen '{s.id}'", source) for s in spec.screens for source in s.sources]
    problems = []
    for section, source in claims:
        if source.path in existing:
            continue
        text = f"the source {quote(source.path)} is not a tracked file (a link doesn't count)"
        if similar := by_folded.get(source.path.casefold()):
            text += f"; the file is called {quote(similar)}"
        problems.append(problem("missing-source-file", source.line, section, text))
    return sorted(problems, key=lambda found: found.line)


def fixed_part(route: str | None) -> str | None:
    """The last part of ``route`` that isn't a parameter: ``runs`` for ``/projects/:id/runs``."""
    parts = [p for p in (route or "").split("/") if p and not p.startswith(PARAMETER_STARTS)]
    return parts[-1] if parts else None


def route_parts(spec: UiSpec) -> dict[str, str]:
    """The ``fixed_part`` per existing or changed screen that has one."""
    parts = {s.id: fixed_part(s.route) for s in spec.screens if s.status != "new"}
    return {screen: part for screen, part in parts.items() if part}


def check_routes(spec: UiSpec, found: Collection[str]) -> list[Problem]:
    """A note for each screen whose ``route_parts`` entry is not in ``found``, the parts
    that the caller found in the UI's code. In the file's order."""
    parts = route_parts(spec)
    return [
        problem(
            "route-not-found",
            screen.line,
            f"screen '{screen.id}'",
            f"no UI file mentions {quote(parts[screen.id])} of the route {quote(screen.route)}",
        )
        for screen in spec.screens
        if screen.route and screen.id in parts and parts[screen.id] not in found
    ]

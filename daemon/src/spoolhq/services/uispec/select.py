"""What a ticket gets from a spec, and the spec's images against those that exist."""

from collections.abc import Collection

from spoolhq.services.uispec.model import Problem, UiSpec, UnknownScreenError, problem, quote


def check_references(spec: UiSpec, images: Collection[str]) -> list[Problem]:
    """The spec's reference files against ``images``, the repo-relative paths of the
    images that exist: missing files are errors, unused images and screens without a
    reference are notes. Sorted by line."""
    existing = set(images)
    by_folded = {image.casefold(): image for image in sorted(existing)}
    problems: list[Problem] = []
    used: set[str] = set()
    for screen in spec.screens:
        section = f"screen '{screen.id}'"
        if not screen.references:
            problems.append(problem("no-reference", screen.line, section, "has no reference image"))
        for reference in screen.references:
            if reference.path in existing:
                used.add(reference.path)
                continue
            text = f"the reference {quote(reference.path)} doesn't exist"
            similar = by_folded.get(reference.path.casefold())
            if similar is not None:
                used.add(similar)  # one mistake, so not an unused image as well
                text += f"; the file is called {quote(similar)}"
            problems.append(problem("missing-image", reference.line, section, text))
    problems.extend(
        problem("unused-image", 1, "", f"no screen uses the image {quote(image)}")
        for image in sorted(existing - used)
    )
    return sorted(problems, key=lambda found: found.line)


def shared_text(spec: UiSpec) -> str:
    """The shared sections in the file's order, exactly as written."""
    return joined([section.text for section in spec.shared])


def select(spec: UiSpec, screen_ids: Collection[str]) -> str:
    """The shared sections, then the screens ``screen_ids``, each in the file's order and
    exactly as written; empty without ids. Raises UnknownScreenError."""
    if not screen_ids:
        return ""
    known = [screen.id for screen in spec.screens]
    unknown = [quote(screen_id) for screen_id in screen_ids if screen_id not in known]
    if unknown:
        raise UnknownScreenError(
            f"unknown screen {', '.join(unknown)}; the spec has: {', '.join(known) or 'no screens'}"
        )
    screens = [screen.text for screen in spec.screens if screen.id in screen_ids]
    return joined([section.text for section in spec.shared] + screens)


def same_text(one: str, other: str) -> bool:
    """Whether two sections differ at most in their line endings and the blank lines after."""
    return one.replace("\r\n", "\n").rstrip() == other.replace("\r\n", "\n").rstrip()


def joined(texts: list[str]) -> str:
    """The sections in a row. The file's last one may lack its line ending, which it
    needs when another follows, or that one's heading would end up on its last line."""
    ended = [
        text if text.endswith("\n") else text + ("\r\n" if "\r\n" in text else "\n")
        for text in texts[:-1]
    ]
    return "".join(ended + texts[-1:])

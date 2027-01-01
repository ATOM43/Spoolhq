"""``describe_project()``: one read-only planner run that says what an existing project does
today, writing no files.

The agent's ``<description>`` block is untrusted. Code checks every path against the commit,
cleans every text to one plain line, and writes ``CONTEXT.md`` from what is left
(``description_text``), so nothing the agent formats or orders gets into it. A feature that no
code shows becomes a claim for the user to look at. An answer whose shape can't be read, or
without a feature, is retried once with the reason, then fails with ``NO_DESCRIPTION``.
"""

import re
import threading
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from spoolhq.services.agents import (
    AgentPolicy,
    AgentRunner,
    Outcome,
    reads_with_shell,
    repo_settings_refusal,
)
from spoolhq.services.agents.runner import RawCallback
from spoolhq.services.context.render import code
from spoolhq.services.gates import redact
from spoolhq.services.git import GitError
from spoolhq.services.git.commit_folder import LINK, SUBMODULE, tree_entries
from spoolhq.services.planner.asking import Unreadable, ask, read_block
from spoolhq.services.planner.model import PlannerError, one_line
from spoolhq.services.planner.planner import PROMPTS_DIR
from spoolhq.services.planner.prompt import render_describe_prompt
from spoolhq.services.projects import Claim, FeatureText, Project, plan_files, run_data_dir

NO_DESCRIPTION = "The description couldn't be read"
ONLY_DOCS = "Only documentation shows it, no code"
NO_FILES = "None of the files it names is in the repository"
TEXT_MAX = 20_000
BUILT = "How it is built"
"""The heading of the structure, which is named like a feature when it is left out."""
MAX_FEATURES, MAX_FILES, MAX_ENTRIES = 40, 5, 20
NAME_MAX, WHAT_MAX, LINE_MAX, LONG_MAX = 80, 500, 250, 800
FULL_MAX = 4_000
"""Of a feature's text in the answer: ``WHAT_MAX`` of it go into ``CONTEXT.md``, and the user
gets the rest beside it."""
_SHORTER = (
    *((WHAT_MAX, files) for files in (MAX_FILES, 3, 2)),
    *((size, 2) for size in (400, 350, 300, 250)),
    *((size, 1) for size in (250, 200, 150)),
)
"""How long a feature's text is and how many files it names, tried until the whole fits."""
_DOC_ENDINGS = (".md", ".rst", ".txt")
_TAG = re.compile(r"<\s*/[^<>]*>|<!--|-->")
_LINK = re.compile(r"!?\[([^\[\]]*)\]\([^()]*\)")
_BLOCK = re.compile(
    r"(?:#{1,6}(?=\s|$)|[-+*](?=\s|$)|\d+[.)](?=\s|$)|>|\||`{3,}|~{3,}|[-=*_]{3,})\s*"
)
"""What makes a heading, a list, a quote, a table, a code block or a line at a line's start."""


class _Loose(BaseModel):
    """A key that isn't asked for changes nothing."""

    model_config = ConfigDict(extra="ignore", strict=True)


class _Feature(_Loose):
    name: str
    what: str
    files: list[str] = Field(default_factory=list)


class _Part(_Loose):
    path: str
    what: str


class _Claim(_Loose):
    claim: str
    source: str | None = None
    why: str = ""


class _Answer(_Loose):
    summary: str
    features: list[_Feature] = Field(min_length=1, max_length=MAX_FEATURES)
    structure: list[_Part] = Field(default_factory=list)
    data: str | None = None
    outside: list[str] = Field(default_factory=list)
    unconfirmed: list[_Claim] = Field(default_factory=list)


@dataclass(frozen=True)
class Feature:
    name: str
    what: str
    files: tuple[str, ...]


@dataclass(frozen=True)
class Description:
    """A checked answer: each text is one plain line, each path is in the commit."""

    summary: str
    features: tuple[Feature, ...]
    structure: tuple[tuple[str, str], ...]
    data: str | None
    outside: tuple[str, ...]
    unconfirmed: tuple[Claim, ...]


@dataclass(frozen=True)
class DescriptionText:
    """``CONTEXT.md``, and what of the features isn't in it, in full."""

    text: str
    shortened: tuple[FeatureText, ...] = ()
    left_out: tuple[FeatureText, ...] = ()


@dataclass(frozen=True)
class DescribeResult:
    """What one ``describe_project`` call did; ``error`` is None with a ``description``."""

    outcome: Outcome
    error: str | None
    description: Description | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_micro_usd: int | None


@dataclass(frozen=True)
class CommitPaths:
    """What can be named of a commit. Links, submodules and SpoolHQ's own plan can't."""

    files: tuple[str, ...]
    known: frozenset[str]
    """Every file and folder."""
    code: frozenset[str]
    """The files that aren't documentation, and the folders with one."""

    @property
    def folders(self) -> list[str]:
        return sorted({path.split("/")[0] for path in self.files if "/" in path})

    @property
    def docs(self) -> list[str]:
        """The documentation files, those near the root first."""
        found = [path for path in self.files if path not in self.code]
        return sorted(found, key=lambda path: (path.count("/"), path))


def _is_doc(path: str) -> bool:
    lower = path.casefold()
    return lower.endswith(_DOC_ENDINGS) or lower.startswith("docs/")


def _with_folders(files: Collection[str]) -> frozenset[str]:
    above = {str(folder) for file in files for folder in PurePosixPath(file).parents}
    return frozenset({*files, *above} - {"."})


def commit_paths(repo: Path, commit: str) -> CommitPaths:
    """Raises GitError."""
    files = tuple(
        path
        for path, entry in tree_entries(repo, commit).items()
        if entry.mode not in (LINK, SUBMODULE) and path.isprintable() and not plan_files([path])
    )
    code_files = [path for path in files if not _is_doc(path)]
    return CommitPaths(files, _with_folders(files), _with_folders(code_files))


def plain(text: str, limit: int) -> str:
    """Untrusted ``text`` as one line of plain text, at most ``limit`` characters, without
    secrets, closing tags, links and what Markdown takes for a block."""
    line = one_line(redact(text.encode("utf-8", "replace").decode("utf-8")))[: limit * 4]
    before = None
    while line != before:  # what is left can be one again
        before = line
        line = _LINK.sub(r"\1", _TAG.sub("", line)).strip()
        if block := _BLOCK.match(line):
            line = line[block.end() :]
    line = redact(line)  # what was taken out could have split a secret
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _known(path: str, paths: CommitPaths) -> str | None:
    """``path`` as the commit has it; None when it isn't there, so also for ``..`` and ``/``."""
    path = path.strip().removeprefix("./").rstrip("/")
    return path if path in paths.known else None


def parse_description(final_text: str, paths: CommitPaths) -> Description:
    """The checked answer. Unreadable when its shape is wrong, or no feature is left."""
    try:
        raw = _Answer.model_validate(read_block(final_text, "description"))
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "the JSON"
        raise Unreadable(f"{where}: {first['msg']}") from None
    if not (summary := plain(raw.summary, LONG_MAX)):
        raise Unreadable("summary: must not be empty")
    features, claims = [], []
    for number, item in enumerate(raw.features, start=1):
        name, what = plain(item.name, NAME_MAX), plain(item.what, FULL_MAX)
        if not name or not what:
            raise Unreadable(f"feature {number} needs a name and a text")
        found = dict.fromkeys(p for file in item.files if (p := _known(file, paths)))
        if shown := [path for path in found if path in paths.code]:
            # A file of code stays when only some fit.
            kept = [*shown[:1], *(path for path in found if path != shown[0])][:MAX_FILES]
            features.append(Feature(name, what, tuple(kept)))
        else:
            source = next(iter(found), None)
            why = NO_FILES if source is None else ONLY_DOCS
            claims.append(Claim(claim=f"{name}: {what}", source=source, why=why))
    if not features:
        raise Unreadable("no feature names a file of code that is in the repository")
    claims += [
        Claim(claim=claim, source=_known(item.source or "", paths), why=plain(item.why, LINE_MAX))
        for item in raw.unconfirmed[:MAX_ENTRIES]
        if (claim := plain(item.claim, WHAT_MAX))
    ]
    structure = [
        (path, what)
        for item in raw.structure
        if (path := _known(item.path, paths)) and (what := plain(item.what, LINE_MAX))
    ]
    outside = [line for item in raw.outside if (line := plain(item, LINE_MAX))]
    return Description(
        summary=summary,
        features=tuple(features),
        structure=tuple(structure[:MAX_ENTRIES]),
        data=plain(raw.data or "", LONG_MAX) or None,
        outside=tuple(outside[:MAX_ENTRIES]),
        unconfirmed=tuple(claims),
    )


def _cut(text: str, limit: int) -> str:
    """At most ``limit`` characters: whole sentences when the first one fits, else words."""
    if len(text) <= limit:
        return text
    if (end := text.rfind(". ", 0, limit)) > 0:
        return text[: end + 1]
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip() + "…"


def _render(
    project: str, found: Description, commands: Mapping[str, str], what_max: int, max_files: int
) -> str:
    parts = [f"# {project}", found.summary, "## Features"]
    for feature in found.features:
        files = ", ".join(code(path) for path in feature.files[:max_files])
        parts += [f"### {feature.name}", _cut(feature.what, what_max), f"Files: {files}"]
    lists = {
        BUILT: [f"{code(path)}: {what}" for path, what in found.structure],
        "Data": found.data,
        "Other services": found.outside,
        "Commands": [f"{name}: {code(command)}" for name, command in commands.items()],
    }
    for title, content in lists.items():
        if content:
            text = content if isinstance(content, str) else "\n".join(f"- {c}" for c in content)
            parts += [f"## {title}", text]
    return redact("\n\n".join(parts) + "\n")


def description_text(
    project: str, found: Description, commands: Mapping[str, str]
) -> DescriptionText:
    """``CONTEXT.md``, at most ``TEXT_MAX`` characters. When it doesn't fit, the features' texts
    get shorter, then the structure goes, then the last features."""
    every = found.features
    left: list[FeatureText] = []
    for what_max, max_files in _SHORTER:
        text = _render(project, found, commands, what_max, max_files)
        if len(text) <= TEXT_MAX:
            break
    else:
        if found.structure:
            left = [
                FeatureText(name=BUILT, what="; ".join(f"{p}: {w}" for p, w in found.structure))
            ]
            found = replace(found, structure=())
        while len(text := _render(project, found, commands, what_max, max_files)) > TEXT_MAX:
            if len(found.features) == 1:  # only the user's own commands can be that long
                text = text[: TEXT_MAX - 1].rstrip() + "\n"
                break
            found = replace(found, features=found.features[:-1])
    full = [FeatureText(name=feature.name, what=feature.what) for feature in every]
    there = len(found.features)
    return DescriptionText(
        text=text,
        shortened=tuple(f for f in full[:there] if len(f.what) > what_max),
        left_out=(*left, *full[there:]),
    )


def describe_project(
    settings: Project,
    commit: str,
    runner: AgentRunner,
    *,
    projects_dir: Path,
    home: Path,
    cancel: threading.Event,
    model: str | None = None,
    on_raw: RawCallback | None = None,
    code_map: str | None = None,
) -> DescribeResult:
    """Describe ``commit``, which is checked out, with the planner's policy, turns and budget.

    Raises PlannerError before the agent starts (unreadable commit, repo agent settings) and
    whatever ``runner.run`` raises then; everything after the agent started is in the result.
    """
    try:
        paths = commit_paths(settings.repo_path, commit)
    except GitError as exc:
        raise PlannerError(str(exc)) from exc
    if not paths.code:
        raise PlannerError("The repository has no code to describe yet")
    policy = AgentPolicy.read_only_for(settings.repo_path, home, role="planner")
    if refused := repo_settings_refusal(runner, settings.repo_path):
        raise PlannerError(refused)
    limit = settings.agents.budget_per_ticket

    def prompt(previous_error: str | None) -> str:
        return render_describe_prompt(
            paths.folders,
            paths.docs,
            previous_error=previous_error,
            override_dir=run_data_dir(settings.name, projects_dir) / PROMPTS_DIR,
            code_map=code_map,
            code_map_chars=settings.context.code_map_chars,
            shell_reads=reads_with_shell(runner.name),
        )

    answer = ask(
        runner,
        policy,
        prompt,
        lambda text: parse_description(text, paths),
        unreadable=NO_DESCRIPTION,
        max_tokens=limit.tokens if limit is not None else None,
        cancel=cancel,
        model=model,
        on_raw=on_raw,
    )
    return DescribeResult(
        outcome=answer.outcome,
        error=answer.error,
        description=answer.value,
        input_tokens=answer.input_tokens,
        output_tokens=answer.output_tokens,
        cache_read_tokens=answer.cache_read_tokens,
        cost_micro_usd=answer.cost_micro_usd,
    )

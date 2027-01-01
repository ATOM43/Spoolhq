"""An agent reads the worst files and says what code can't measure. It is read-only, and it gets
a fresh copy of the commit: the project's commands ran in the one before."""

from collections.abc import Iterable, Mapping
from typing import Any

from spoolhq.services.agents import (
    AgentPolicy,
    BackendUnavailableError,
    PolicyError,
    reads_with_shell,
    repo_settings_refusal,
)
from spoolhq.services.audit.answer import Code, Earlier, Read, parse_answer
from spoolhq.services.audit.look import Failed, Look, Measured, NotMeasured, Reading
from spoolhq.services.audit.model import KINDS, Finding
from spoolhq.services.audit.pick import look_over
from spoolhq.services.git import detached_worktree
from spoolhq.services.planner import ask, plain, render_audit_prompt
from spoolhq.services.planner.planner import PROMPTS_DIR

MAX_TURNS = 60
MAX_TOLD = 60
"""The most measured findings, and the most earlier ones, that the agent gets."""
NO_ANSWER = "The agent's answer couldn't be read"


def _told(item: Finding, *keys: str) -> dict[str, Any]:
    data = item.model_dump(include={"id", "kind", "file", "line", "text", *keys})
    return {key: value for key, value in data.items() if value}


def earlier_findings(look: Look) -> list[Finding]:
    """What agents read before and nobody called fixed."""
    found = look.before.findings if look.before else []
    return [item for item in found if KINDS[item.kind] == "read"]


def _now(item: Finding, said: Earlier | None, code: Code) -> Finding | None:
    """An earlier finding as it is now; None when it is gone."""
    path = item.file or ""
    place = code.again(path, item.line or 1, item.quote or "")
    if place is None or (said and said.state == "fixed"):
        return None
    there = said is not None and said.state == "still_there"
    if there and said and (moved := code.place(path, said.line, said.quote)):
        place = moved[0]
    places = [code.again(other.file, other.line, other.quote) for other in item.places]
    return item.model_copy(
        update={
            "line": place.line,
            "quote": " ".join(place.quote.split()),
            "places": tuple(other for other in places if other),
            "looked_at": there,
        }
    )


def carried(look: Look, said: Mapping[str, Earlier] | None = None) -> dict[str, Finding]:
    """The earlier findings that aren't gone, by id. Only the agent's "fixed" or a file that
    isn't there any more ends one."""
    code, said = Code(look), said or {}
    found = ((item.id, _now(item, said.get(item.id), code)) for item in earlier_findings(look))
    return {key: item for key, item in found if item}


def _joined(look: Look, read: Read) -> Iterable[Finding]:
    """The earlier findings and the new ones. The same fault, found again in other words, keeps
    its id."""
    found = carried(look, read.earlier)
    places = {(item.kind, item.file, item.line): key for key, item in found.items()}
    for item in read.findings:
        key = item.id if item.id in found else places.get((item.kind, item.file, item.line))
        found[key or item.id] = item.model_copy(update={"id": key or item.id})
    return found.values()


def _ask(look: Look, reading: Reading) -> tuple[Read, int]:
    """The checked answer and how many files the agent was given."""
    runner = reading.runner()
    files, folders = look_over(look)
    if not files:
        raise NotMeasured("there is no code to read")
    left_out = set(look.choice.leave_out)
    measured = [item for item in look.found if item.id not in left_out]
    measured = sorted(measured, key=lambda f: (-f.weight, -f.number, f.file or "", f.id))[:MAX_TOLD]
    earlier = [item for item in earlier_findings(look) if item.id not in left_out][:MAX_TOLD]
    target = look.choice.target if look.choice.confirmed else None
    settings, code = look.settings, Code(look)
    asked = {item.id for item in earlier}
    with detached_worktree(settings.repo_path, look.worktree, look.commit) as worktree:
        if refused := repo_settings_refusal(runner, worktree):
            raise NotMeasured(refused)
        code_map = reading.code_map(worktree)
        look.check_cancel()

        def prompt(previous_error: str | None) -> str:
            return render_audit_prompt(
                [f"{item.path}: {item.why}" for item in files],
                folders,
                [_told(item, "cycle") for item in measured],
                [_told(item, "severity", "quote") for item in earlier],
                structure=target.model_dump(exclude={"summary"}) if target else None,
                wish=reading.wish,
                previous_error=previous_error,
                override_dir=look.run_data / PROMPTS_DIR,
                code_map=code_map,
                code_map_chars=settings.context.code_map_chars,
                shell_reads=reads_with_shell(runner.name),
            )

        limit = settings.agents.budget_per_ticket
        answer = ask(
            runner,
            AgentPolicy.read_only_for(worktree, look.home, role="planner"),
            prompt,
            lambda text: parse_answer(text, code, asked),
            unreadable=NO_ANSWER,
            max_tokens=limit.tokens if limit is not None else None,
            max_turns=MAX_TURNS,
            cancel=look.cancel,
        )
    reading.used = answer
    look.check_cancel()
    if answer.value is None:
        raise Failed(plain(answer.error or NO_ANSWER, 400))
    return answer.value, len(files)


def measure_read(look: Look) -> Measured:
    if look.reading is None:
        raise NotMeasured("only what code measures was asked for")
    if look.refused:
        raise NotMeasured(look.refused)
    try:
        read, files = _ask(look, look.reading)
    except (BackendUnavailableError, PolicyError) as exc:
        raise NotMeasured(str(exc)) from exc
    look.target = read.target
    if look.choice.confirmed and look.choice.target:
        look.target = look.choice.target.model_copy(update={"summary": read.target.summary})
    return Measured(
        _joined(look, read),
        {"files": files, "findings": len(read.findings), "dropped": read.dropped},
    )

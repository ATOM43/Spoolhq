"""The merge policy: whether an approved ticket can land by itself or needs a person.

Plain values in, a ``PolicyDecision`` out; no git, no I/O. Every rule is evaluated and
every one that holds is recorded. ``delivery_mode`` turns a decision into how the work
lands. Computing the inputs (the squash diff's files) is ``services/git/diffstat.py``;
the wiring is ``Delivery`` (``delivery.py``). See ``docs/merge-policy.md``.
"""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from spoolhq.services.git import ChangedFile
from spoolhq.services.projects import LOCKFILES

DeliveryMode = Literal["direct", "pr", "approval"]
LISTED_PATHS = 10
SUMMARY_CHARS = 200


@dataclass(frozen=True)
class RuleHit:
    rule: str
    """``review_required``, ``diff_size``, ``protected_paths``, ``new_dependencies``,
    ``needs_human``, ``unanchored_criteria``, ``resolver_touched``,
    ``unverified_items`` or ``hold_mode``."""
    detail: str


@dataclass(frozen=True)
class PolicyDecision:
    needs_human: bool
    rules: tuple[RuleHit, ...]


@lru_cache(maxsize=256)
def _compile(pattern: str) -> re.Pattern[str]:
    parts = pattern.split("/")
    regex = ""
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        if part == "**":
            regex += ".*" if last else "(?:[^/]+/)*"
            continue
        for char in part:
            regex += "[^/]*" if char == "*" else "[^/]" if char == "?" else re.escape(char)
        regex += "" if last else "/"
    return re.compile(regex)


def path_matches(pattern: str, path: str) -> bool:
    """Whether the repo-relative POSIX ``path`` matches ``pattern``, case-sensitively:
    ``*`` and ``?`` stay within one folder, ``**`` spans any number of folders (none
    too). Platform-independent, unlike ``fnmatch``."""
    return _compile(pattern).fullmatch(path) is not None


def listed(paths: Sequence[str]) -> str:
    text = ", ".join(paths[:LISTED_PATHS])
    more = len(paths) - LISTED_PATHS
    return text + (f" and {more} more" if more > 0 else "")


def evaluate(
    *,
    review_required: bool,
    changes: Sequence[ChangedFile],
    max_diff_lines: int,
    protected: Sequence[str],
    reviewer_summary: str | None,
    hold: bool = False,
    new_dependencies: Sequence[str] = (),
    unanchored: bool = False,
    resolver: str | None = None,
    unverified: Sequence[int] = (),
    exempt: Collection[str] = (),
) -> PolicyDecision:
    """Apply every rule. ``reviewer_summary`` is set when the reviewer said
    ``needs_human`` (listed first, so a person reads it first); ``hold`` is
    ``run.integration: hold``; ``new_dependencies`` the names the diff adds to its
    manifests (empty when ``merge_policy.new_dependencies`` is ``allow``); ``unanchored``
    a ticket with ``unanchored_criteria`` in unattended mode; ``resolver`` what the block
    resolver changed on the ticket (T95); ``unverified`` the "Done when" items its review
    could not verify, passed on by ``unverified.waivable`` (T114);
    ``exempt`` the paths ``protected`` doesn't count for (``setup.exempt_paths``)."""
    hits: list[RuleHit] = []
    if reviewer_summary is not None:
        summary = " ".join(reviewer_summary.split())[:SUMMARY_CHARS]
        hits.append(RuleHit("needs_human", summary or "the reviewer asked for a person"))
    if review_required:
        hits.append(RuleHit("review_required", "the ticket is marked review_required"))
    lines = sum(
        change.added + change.removed
        for change in changes
        if change.path.rsplit("/", 1)[-1] not in LOCKFILES
    )
    if lines > max_diff_lines:
        hits.append(RuleHit("diff_size", f"{lines} lines > {max_diff_lines}"))
    names = [name for change in changes for name in (change.old_path, change.path) if name]
    matched = [
        name
        for name in dict.fromkeys(names)
        if name not in exempt and any(path_matches(pattern, name) for pattern in protected)
    ]
    if matched:
        hits.append(RuleHit("protected_paths", listed(matched)))
    if new_dependencies:
        hits.append(RuleHit("new_dependencies", listed(new_dependencies)))
    if unanchored:
        hits.append(RuleHit("unanchored_criteria", "no gate checks its criteria beyond smoke"))
    if resolver is not None:
        hits.append(RuleHit("resolver_touched", resolver))
    if unverified:
        numbers = ", ".join(str(index) for index in unverified)
        hits.append(RuleHit("unverified_items", f"unverified items: {numbers}"))
    if hold:
        hits.append(RuleHit("hold_mode", "run.integration is hold"))
    return PolicyDecision(needs_human=bool(hits), rules=tuple(hits))


GRANTED_UNATTENDED = ("review_required", "diff_size")
"""Rules that only ask a person, which unattended mode grants."""


def waive(
    decision: PolicyDecision, allow: Sequence[str]
) -> tuple[PolicyDecision, list[dict[str, str]]]:
    """Unattended mode: drop the rules it grants and those ``run.unattended_allow``
    names; the decision left, and each waived rule with ``by`` (``unattended`` or
    ``configuration``). ``hold_mode`` is an explicit setting and is never waived."""
    kept, waived = [], []
    for hit in decision.rules:
        by = "unattended" if hit.rule in GRANTED_UNATTENDED else None
        by = by or ("configuration" if hit.rule in allow else None)
        if by is None:
            kept.append(hit)
        else:
            waived.append({"rule": hit.rule, "detail": hit.detail, "by": by})
    return PolicyDecision(needs_human=bool(kept), rules=tuple(kept)), waived


def delivery_mode(decision: PolicyDecision, has_remote: bool) -> DeliveryMode:
    """``direct`` when no rule holds. Otherwise a person decides: in a pull request with
    a GitHub remote, else (and always for ``hold_mode``) by local approval."""
    if not decision.needs_human:
        return "direct"
    if has_remote and all(hit.rule != "hold_mode" for hit in decision.rules):
        return "pr"
    return "approval"


def describe(rules: Sequence[RuleHit] | Sequence[dict[str, Any]]) -> str:
    """``needs you: diff_size (812 lines > 400), protected_paths (.github/ci.yml)``, or
    ``""`` when no rule holds."""
    pairs = [
        (hit.rule, hit.detail) if isinstance(hit, RuleHit) else (hit["rule"], hit["detail"])
        for hit in rules
    ]
    if not pairs:
        return ""
    return "needs you: " + ", ".join(f"{rule} ({detail})" for rule, detail in pairs)


def as_record(decision: PolicyDecision, mode: DeliveryMode, **extra: Any) -> dict[str, Any]:
    """The decision as stored on the run and in its ``policy.decision`` event."""
    rules = [{"rule": hit.rule, "detail": hit.detail} for hit in decision.rules]
    return {"mode": mode, "rules": rules, **extra}

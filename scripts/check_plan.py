"""Fail when Plan.md (the ticket index) and docs/plan/T<NN>-*.md (one file per ticket)
disagree, or when PROGRESS.md's short entries break their rules.

Run by `just lint`. Files match rows on the `T<NN>` prefix alone, so a file's slug is
cosmetic. Checks: every row has exactly one file and every file a row; no ID is listed
twice; each row links to its file; a file's estimate equals its row's; the stated ticket
count and hours match the table; every ID in the critical path and the Depends on cells
has a row; each file has its heading, purpose line, Depends on · estimate line, scope
and Done when checklist. PROGRESS.md's entries are its `## ` headings after the "What
exists" summary: at most 5, each at most 80 words below its heading, each naming its
ticket as `## T<NN> · ` and linking that ticket's file, which must have a `## Progress`
section holding the full note (so the oldest entry can simply be deleted); an entry
whose heading names no ticket must link docs/plan/unticketed.md instead. There is no
docs/progress-archive.md. Standard library only, so it runs before any dependency is
installed.
"""

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROW = re.compile(r"\| (?:\[(T\d+)\]\(([^)]*)\)|(T\d+)) \| .+? \| .+? \| (.+?) \| ([\d.]+) \|")
TOTAL = re.compile(r"\|\s*\| \*\*Total\*\* \|.*\| \*\*([\d.]+)\*\* \|")
STATED = re.compile(r"\*\*(\d+) tickets in \d+ phases, about ([\d.]+) hours\*\*")
CRITICAL = re.compile(r"Critical path\b.*?:(.*)")
FILE_ID = re.compile(r"(T\d+)-.*\.md")
DEPENDS = re.compile(r"(.*\S) \*Depends on: (.+) · ([\d.]+) h\*")
IDS = re.compile(r"\bT\d+\b")
ENTRY_ID = re.compile(r"## (T\d+)\b")
MAX_ENTRIES = 5
MAX_WORDS = 80
ARCHIVE = "docs/progress-archive.md"
UNTICKETED = "docs/plan/unticketed.md"


def file_problems(tid: str, text: str) -> list[str]:
    lines = text.splitlines()
    found = []
    if not lines or not lines[0].startswith(f"### {tid} · "):
        found.append(f"{tid}: file does not start with `### {tid} · <title>`")
    depends = [match for line in lines if (match := DEPENDS.fullmatch(line))]
    if not depends:
        found.append(f"{tid}: no purpose line ending in `*Depends on: … · N h*`")
    if "Done when:" not in lines:
        found.append(f"{tid}: no `Done when:` checklist")
        scope_end, checks = len(lines), []
    else:
        scope_end = lines.index("Done when:")
        checks = [line for line in lines[scope_end:] if line.startswith(("- [ ] ", "- [x] "))]
        if not checks:
            found.append(f"{tid}: `Done when:` has no `- [ ]` items")
    if not any(line.startswith("- ") for line in lines[:scope_end]):
        found.append(f"{tid}: no scope bullets before `Done when:`")
    return found


def entries(text: str) -> list[tuple[str, str]]:
    """PROGRESS.md's entries as (heading without `## `, body), in file order."""
    found: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        if line.startswith("## "):
            found.append((line[3:], []))
        elif found:
            found[-1][1].append(line)
    return [(head, "\n".join(body)) for head, body in found if head != "What exists"]


def progress_problems(root: Path, files: dict[str, list[Path]]) -> list[str]:
    found: list[str] = []
    if (root / ARCHIVE).exists():
        found.append(f"{ARCHIVE} exists; delete it: full notes live in each ticket's file")
    listed = entries((root / "PROGRESS.md").read_text(encoding="utf-8"))
    if len(listed) > MAX_ENTRIES:
        found.append(
            f"PROGRESS.md has {len(listed)} entries, at most {MAX_ENTRIES}; "
            f"delete the oldest, {listed[0][0]!r}"
        )
    for heading, body in listed:
        if (words := len(body.split())) > MAX_WORDS:
            found.append(f"PROGRESS.md: {heading!r} has {words} words, at most {MAX_WORDS}")
        if not (match := ENTRY_ID.match(f"## {heading}")):
            if UNTICKETED not in body:
                found.append(f"PROGRESS.md: {heading!r} names no ticket; link {UNTICKETED}")
            continue
        tid = match[1]
        if tid not in files:
            found.append(f"PROGRESS.md: {heading!r} names {tid}, which has no docs/plan file")
            continue
        path = files[tid][0].relative_to(root).as_posix()
        if "## Progress" not in (root / path).read_text(encoding="utf-8").splitlines():
            found.append(f"PROGRESS.md: {heading!r}: {path} has no `## Progress` section")
        if path not in body:
            found.append(f"PROGRESS.md: {heading!r} doesn't link {path}")
    return found


def problems(root: Path) -> list[str]:
    found: list[str] = []
    index = (root / "Plan.md").read_text(encoding="utf-8")
    rows: dict[str, tuple[str, float, str]] = {}
    row_counts: Counter[str] = Counter()
    for line in index.splitlines():
        if match := ROW.fullmatch(line):
            tid = match[1] or match[3]
            row_counts[tid] += 1
            rows.setdefault(tid, (match[2] or "", float(match[5]), match[4]))
    for tid, count in sorted(row_counts.items()):
        if count > 1:
            found.append(f"Plan.md: {tid} is listed {count} times")

    files: dict[str, list[Path]] = {}
    for path in sorted((root / "docs" / "plan").glob("T*.md")):
        if match := FILE_ID.fullmatch(path.name):
            files.setdefault(match[1], []).append(path)
    for tid, paths in sorted(files.items()):
        names = [path.name for path in paths]
        if len(paths) > 1:
            found.append(f"docs/plan: {tid} has {len(paths)} files: {', '.join(names)}")
        if tid not in rows:
            found.append(f"docs/plan/{names[0]}: {tid} has no row in Plan.md")

    for tid, (link, estimate, depends) in rows.items():
        if tid not in files:
            found.append(f"Plan.md: {tid} has no docs/plan/{tid}-*.md file")
            continue
        path = files[tid][0]
        if link != path.relative_to(root).as_posix():
            found.append(f"Plan.md: {tid} should link to {path.relative_to(root).as_posix()}")
        text = path.read_text(encoding="utf-8")
        found += file_problems(tid, text)
        for line in text.splitlines():
            if (match := DEPENDS.fullmatch(line)) and float(match[3]) != estimate:
                found.append(f"{tid}: file estimate {match[3]} h != Plan.md row {estimate:g} h")
        for dep in IDS.findall(depends):
            if dep not in rows:
                found.append(f"Plan.md: {tid} depends on {dep}, which has no row")

    column = sum(estimate for _, estimate, _ in rows.values())
    stated: list[tuple[str, str]] = []
    if total := TOTAL.search(index):
        stated.append(("Total row", total[1]))
    else:
        found.append("Plan.md: no `**Total**` row")
    if overview := STATED.search(index):
        stated.append(("overview", overview[2]))
        if int(overview[1]) != len(rows):
            found.append(f"Plan.md: overview says {overview[1]} tickets, table has {len(rows)}")
    else:
        found.append("Plan.md: no `**N tickets in M phases, about H hours**` line")
    for where, value in stated:
        if abs(float(value) - column) > 1e-9:
            found.append(f"Plan.md: {where} says {value} h, Est. column sums to {column:g} h")

    for match in CRITICAL.finditer(index):
        for tid in IDS.findall(match[1]):
            if tid not in rows:
                found.append(f"Plan.md: critical path names {tid}, which has no row")
    return found + progress_problems(root, files)


def main() -> int:
    found = problems(ROOT)
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

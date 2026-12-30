"""Wait for the current commit's CI runs and print each one's conclusion.

Run as `just ci-wait` after pushing; don't write another watcher (DECISIONS 560). It waits only
for the push's runs, then adds one line about the last finished "Other systems" run (macOS and
Windows, nightly), which never changes the exit code. `just ci-others` (`--others`) starts that
workflow on `main` and waits for the run it started (DECISIONS 752). `just ci-last` (`--last`)
waits for nothing: it prints how the last finished push runs on `main` ended (DECISIONS 780).
The wait takes the full SHA from `git rev-parse HEAD` (`gh run list --commit` matches only a
full SHA; a short one matches nothing, silently), lists runs only to learn their IDs, and asks
each ID for its status with `gh run view`, so a run counts as done only when GitHub says it is
`completed`. While it waits, a poll whose `gh` call failed is repeated at the next one, and
MAX_FAILURES in a row end the wait; `gh workflow run` is never repeated, since that would start
a second run. It is finished when every run it knows is completed and a fresh list names no new
one. Exit 0 if every run succeeded, 1 if any did not, 2 if no run appeared, the wait timed out,
`gh` failed or its answer can't be read, or `--others` refused because HEAD isn't the pushed
main.
Standard library only; `gh` must be logged in.
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

POLL_S = 20.0
APPEAR_S = 180.0
"""How long to wait for the first run after a push before giving up."""
PASSED = frozenset({"success", "skipped", "neutral"})
OTHERS = "other-systems.yml"
RUN_FIELDS = "databaseId,conclusion,headSha,createdAt,workflowName"
MAX_FAILURES = 5
"""Polls in a row that may fail before the wait gives up."""

Gh = Callable[[list[str]], str]


class GhError(Exception):
    """A `gh` call failed; the message is gh's own error text."""


def tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        sys.exit(f"ci-wait: {name} is not on PATH")
    return path


def real_gh(args: list[str]) -> str:
    done = subprocess.run([tool("gh"), *args], capture_output=True, text=True, check=False)  # noqa: S603
    if done.returncode != 0:
        raise GhError(done.stderr.strip() or f"gh {args[0]} failed (exit {done.returncode})")
    return done.stdout


def head_sha() -> str:
    done = subprocess.run(  # noqa: S603 - fixed argument list
        [tool("git"), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def run_ids(gh: Gh, sha: str, *filters: str) -> set[int]:
    out = gh(["run", "list", "--commit", sha, *filters, "--limit", "50", "--json", "databaseId"])
    return {int(run["databaseId"]) for run in json.loads(out)}


def view(gh: Gh, run_id: int) -> dict[str, Any]:
    out = gh(["run", "view", str(run_id), "--json", "name,status,conclusion,jobs"])
    data: dict[str, Any] = json.loads(out)
    return data


def wait(
    gh: Gh,
    list_ids: Callable[[], set[int]],
    *,
    timeout_s: float,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[int, dict[str, Any]] | None:
    """Every listed run once all are completed, or None on timeout or no runs. Raises
    GhError when MAX_FAILURES polls in a row failed."""
    start = clock()
    views: dict[int, dict[str, Any]] = {}
    failures = 0
    while True:
        try:
            ids = list_ids()
            for run_id in ids:
                if views.get(run_id, {}).get("status") != "completed":
                    views[run_id] = view(gh, run_id)
        except GhError:
            failures += 1
            if failures == MAX_FAILURES:
                raise
            appeared = True  # unknown, so only the timeout counts
        else:
            failures = 0
            appeared = bool(ids)
            settled = all(views[run_id]["status"] == "completed" for run_id in ids)
            if ids and settled and ids == set(views):
                return views
        elapsed = clock() - start
        if elapsed > timeout_s or (not appeared and elapsed > APPEAR_S):
            return None
        sleep(POLL_S)


def report(views: dict[int, dict[str, Any]]) -> tuple[list[str], bool]:
    """One line per run and per job, and whether every run passed."""
    lines: list[str] = []
    for run_id, run in sorted(views.items(), key=lambda item: item[1]["name"]):
        lines.append(f"{run['name']}: {run['conclusion']} (run {run_id})")
        lines += [f"  {job['name']}: {job['conclusion']}" for job in run.get("jobs", [])]
    return lines, all(run["conclusion"] in PASSED for run in views.values())


def outcome(gh: Gh, name: str, run: dict[str, Any]) -> str:
    """One line about a finished run: its commit, its date and the jobs that failed."""
    where = f"at {run['headSha'][:7]} on {run['createdAt'][:10]} (run {run['databaseId']})"
    if run["conclusion"] in PASSED:
        return f"{name}: passed {where}"
    jobs = view(gh, run["databaseId"])["jobs"]
    failed = [job["name"] for job in jobs if job["conclusion"] not in PASSED]
    return f"{name}: failed {where}: {', '.join(failed)}"


def last_push(gh: Gh) -> int:
    """Print the last finished push run on `main` of each workflow: path filters skip
    workflows, so the newest push alone could hide an older red one. A cancelled run was
    replaced by a newer push and says nothing."""
    query = ["--branch", "main", "--event", "push", "--status", "completed", "--limit", "100"]
    try:
        last: dict[str, dict[str, Any]] = {}
        for run in json.loads(gh(["run", "list", *query, "--json", RUN_FIELDS])):  # newest first
            if run["conclusion"] != "cancelled":
                last.setdefault(run["workflowName"], run)
        lines = [outcome(gh, name, run) for name, run in last.items()]
    except (ValueError, LookupError, TypeError) as error:
        print(f"ci-last: can't read gh's answer ({type(error).__name__})", file=sys.stderr)
        return 2
    if not last:
        print("ci-last: no finished push run on main", file=sys.stderr)
        return 2
    print("\n".join([*lines, last_others(gh)]))
    return 0 if all(run["conclusion"] in PASSED for run in last.values()) else 1


def last_others(gh: Gh) -> str:
    """One line about the last "Other systems" run that tested something; never raises on a bad
    answer. A cancelled run says nothing. A night whose commit the run before it had already
    tested skipped its jobs, which GitHub calls a success even when that run was red."""
    query = ["--workflow", OTHERS, "--status", "completed", "--limit", "100"]
    try:
        found = json.loads(gh(["run", "list", *query, "--json", f"{RUN_FIELDS},event"]))
        runs = [run for run in found if run["conclusion"] != "cancelled"]
        while (
            len(runs) > 1
            and (runs[0]["event"], runs[0]["conclusion"]) == ("schedule", "success")
            and runs[0]["headSha"] == runs[1]["headSha"]
        ):
            del runs[0]
        if not runs:
            return "Other systems: no finished run yet"
        return outcome(gh, "Other systems", runs[0])
    except GhError as error:
        return f"Other systems: the last run could not be read ({error})"
    except (OSError, ValueError, LookupError, TypeError) as error:
        return f"Other systems: the last run could not be read ({type(error).__name__})"


def main(argv: list[str] | None = None, gh: Gh = real_gh) -> int:
    try:
        return run(argv, gh)
    except GhError as error:
        print(f"ci-wait: gh failed: {error}", file=sys.stderr)
        return 2


def run(argv: list[str] | None, gh: Gh) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--timeout-min", type=float, default=60.0)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--others", action="store_true", help="start macOS and Windows on main and wait for them"
    )
    mode.add_argument(
        "--last", action="store_true", help="print the last finished push runs on main; don't wait"
    )
    args = parser.parse_args(argv)
    if args.last:
        return last_push(gh)
    name = "ci-others" if args.others else "ci-wait"
    sha = head_sha()
    filters = ["--event", "push"]
    known: set[int] = set()
    if args.others:
        pushed = gh(["api", "repos/{owner}/{repo}/commits/main", "--jq", ".sha"]).strip()
        if sha != pushed:
            print(
                f"ci-others: HEAD ({sha[:7]}) is not the pushed main ({pushed[:7]}); "
                "push or pull first",
                file=sys.stderr,
            )
            return 2
        filters = ["--workflow", OTHERS, "--event", "workflow_dispatch"]
        known = run_ids(gh, sha, *filters)
        gh(["workflow", "run", OTHERS, "--ref", "main"])
    print(f"{name}: waiting for the CI runs of {sha}", flush=True)
    views = wait(gh, lambda: run_ids(gh, sha, *filters) - known, timeout_s=args.timeout_min * 60)
    if views is None:
        print(f"{name}: no runs appeared, or they did not finish in time", file=sys.stderr)
        code = 2
    else:
        lines, passed = report(views)
        print("\n".join(lines))
        code = 0 if passed else 1
    if not args.others:
        print(last_others(gh))
    return code


if __name__ == "__main__":
    sys.exit(main())

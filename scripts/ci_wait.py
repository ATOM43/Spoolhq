"""Wait for the current commit's CI runs and print each one's conclusion.

Run as `just ci-wait` after pushing; don't write another watcher (DECISIONS 560). It
takes the full SHA from `git rev-parse HEAD` (`gh run list --commit` matches only a full
SHA; a short one matches nothing, silently), lists runs only to learn their IDs, and asks
each ID for its status with `gh run view`, so a run counts as done only when GitHub says
it is `completed`. It is finished when every run it knows is completed and a fresh list
names no new one. Exit 0 if every run succeeded, 1 if any did not, 2 if no run appeared
or the wait timed out. Standard library only; `gh` must be logged in.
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

Gh = Callable[[list[str]], str]


def tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        sys.exit(f"ci-wait: {name} is not on PATH")
    return path


def real_gh(args: list[str]) -> str:
    done = subprocess.run([tool("gh"), *args], capture_output=True, text=True, check=True)  # noqa: S603
    return done.stdout


def head_sha() -> str:
    done = subprocess.run(  # noqa: S603 - fixed argument list
        [tool("git"), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def run_ids(gh: Gh, sha: str) -> set[int]:
    out = gh(["run", "list", "--commit", sha, "--limit", "50", "--json", "databaseId"])
    return {int(run["databaseId"]) for run in json.loads(out)}


def view(gh: Gh, run_id: int) -> dict[str, Any]:
    out = gh(["run", "view", str(run_id), "--json", "name,status,conclusion,jobs"])
    data: dict[str, Any] = json.loads(out)
    return data


def wait(
    gh: Gh,
    sha: str,
    *,
    timeout_s: float,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[int, dict[str, Any]] | None:
    """Every run of ``sha`` once all are completed, or None on timeout or no runs."""
    start = clock()
    views: dict[int, dict[str, Any]] = {}
    while True:
        ids = run_ids(gh, sha)
        for run_id in ids:
            if views.get(run_id, {}).get("status") != "completed":
                views[run_id] = view(gh, run_id)
        settled = all(views[run_id]["status"] == "completed" for run_id in ids)
        if ids and settled and ids == set(views):
            return views
        elapsed = clock() - start
        if elapsed > timeout_s or (not ids and elapsed > APPEAR_S):
            return None
        sleep(POLL_S)


def report(views: dict[int, dict[str, Any]]) -> tuple[list[str], bool]:
    """One line per run and per job, and whether every run passed."""
    lines: list[str] = []
    for run_id, run in sorted(views.items(), key=lambda item: item[1]["name"]):
        lines.append(f"{run['name']}: {run['conclusion']} (run {run_id})")
        lines += [f"  {job['name']}: {job['conclusion']}" for job in run.get("jobs", [])]
    return lines, all(run["conclusion"] in PASSED for run in views.values())


def main(argv: list[str] | None = None, gh: Gh = real_gh) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--timeout-min", type=float, default=60.0)
    args = parser.parse_args(argv)
    sha = head_sha()
    print(f"ci-wait: waiting for the CI runs of {sha}", flush=True)
    views = wait(gh, sha, timeout_s=args.timeout_min * 60)
    if views is None:
        print("ci-wait: no runs appeared, or they did not finish in time", file=sys.stderr)
        return 2
    lines, passed = report(views)
    print("\n".join(lines))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

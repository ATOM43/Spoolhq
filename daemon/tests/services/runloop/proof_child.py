"""Run the bug proof of T01 and die (``os._exit(1)``) at the step ``argv[1]``: ``put`` (the
worktree is there, its files are not), ``install``, ``test`` or ``remove``.

Run by ``test_bug_proof.py`` as ``python -m tests.services.runloop.proof_child <step> <repo>
<worktrees> <workspace>``, with the test's ``SPOOLHQ_HOME`` in the environment.
"""

import os
import sys
from pathlib import Path
from typing import Any

from spoolhq.services.gates import GateRun, run_gates
from spoolhq.services.runloop import bug_proof
from tests.services.runloop.test_bug_proof import Bug


def main(step: str, repo: Path, root: Path, workspace: Path) -> None:
    def gates(tree: Path, commands: dict[str, str], *args: Any, **more: Any) -> GateRun:
        if step == "install":
            os._exit(1)
        ran = {"install": commands["install"]} if step == "test" else commands
        run_gates(tree, ran, *args, **more)
        os._exit(1)

    bug = Bug(repo, root, workspace)
    bug.attach(root / "demo" / "T01")
    if step == "put":
        bug_proof._put = lambda *_args: os._exit(1)
    bug_proof.run_gates = gates  # type: ignore[assignment,attr-defined]
    bug.prove()


if __name__ == "__main__":
    main(sys.argv[1], *(Path(path) for path in sys.argv[2:]))

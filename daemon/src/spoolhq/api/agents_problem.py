"""``agents_problem`` of the project view (T130): the check a run makes before it starts,
kept for a moment, because it asks each CLI for its version and login and the app reads the
project again on every event."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

from spoolhq.services.endpoints.resolve import first_problem
from spoolhq.services.projects import Agents

KEEP_S = 20.0


class AgentsProblems:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._kept: dict[str, tuple[str, float, str | None]] = {}

    def of(self, project: str, agents: Agents, home: Path, worktrees_dir: Path) -> str | None:
        """Why a role can't start, or None; asked again when ``agents`` changed."""
        key = agents.model_dump_json()
        with self._lock:
            kept = self._kept.get(project)
        if kept is not None and kept[0] == key and self._clock() - kept[1] < KEEP_S:
            return kept[2]
        found = first_problem(agents, home, worktrees_dir)
        with self._lock:
            self._kept[project] = (key, self._clock(), found)
        return found

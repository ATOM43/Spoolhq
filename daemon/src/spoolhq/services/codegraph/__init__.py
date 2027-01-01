"""Code graph: a map of the repository from Graphify, for the agent's prompt.

``refresh(source, workspace, home)`` builds or incrementally updates the graph of ``source``
with the project's cache in ``<workspace>/.spoolhq/codegraph/`` and returns the report's
summary. The Graphify it runs is SpoolHQ's own, fetched into the SpoolHQ home when it is
first needed; ``status(home)`` says whether it is there. Without a map ``refresh`` raises
``NoCodeMap`` with the reason, and callers carry on. ``import_edges`` says which file imports
which, from a graph of its own. This package imports no other service
package; callers pass plain paths in. See ``docs/codegraph.md``.
"""

from spoolhq.services.codegraph.cache import CACHE_DIR, MAPPING, CodeMap, cache_dir, refresh
from spoolhq.services.codegraph.download import IsStopped, Say
from spoolhq.services.codegraph.errors import GraphifyError, NoCodeMap, Stopped
from spoolhq.services.codegraph.imports import import_edges, in_languages
from spoolhq.services.codegraph.program import Status, megabytes, status
from spoolhq.services.codegraph.report import summary

__all__ = [
    "CACHE_DIR",
    "CodeMap",
    "GraphifyError",
    "IsStopped",
    "MAPPING",
    "NoCodeMap",
    "Say",
    "Status",
    "Stopped",
    "cache_dir",
    "import_edges",
    "in_languages",
    "megabytes",
    "refresh",
    "status",
    "summary",
]

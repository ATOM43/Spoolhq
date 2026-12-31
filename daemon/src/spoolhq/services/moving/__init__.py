"""Moving a project's plan into its repository, or back to this machine (T159).

``move_plan`` is the way in, for the daemon and the CLI; ``preview`` says what it would do.
``into.py`` and ``back.py`` have the steps of each direction, in an order that makes a stop at
any point harmless: ``project.yaml`` changes in one write, and until then the plan is where it
was. ``.spoolhq/move.json`` says that a move isn't finished; the same call finishes it. The
caller makes sure that nothing works on the project. See ``docs/project-yaml.md#moving-the-plan``.
"""

from spoolhq.services.moving.into import FIRST, MESSAGE
from spoolhq.services.moving.job import MoveRefused
from spoolhq.services.moving.move import PLACES, Preview, finish_open_moves, move_plan, preview

__all__ = [
    "FIRST",
    "MESSAGE",
    "PLACES",
    "MoveRefused",
    "Preview",
    "finish_open_moves",
    "move_plan",
    "preview",
]

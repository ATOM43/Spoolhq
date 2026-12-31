"""How a code map ends without a map."""


class NoCodeMap(Exception):
    """There is no map; the message is the reason, for the user. The work goes on."""


class Stopped(Exception):
    """A cancel, a pause or a shutdown stopped it: no reason to give, and nothing failed."""


class GraphifyError(Exception):
    """A Graphify command failed, timed out or could not start."""

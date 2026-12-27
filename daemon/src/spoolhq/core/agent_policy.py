"""Agent policy constants shared by ``services/agents``, ``services/context`` and
``services/gates``.

They live in ``core`` because those packages must not import another service.
"""

from collections.abc import Collection, Mapping

# The git commands the prompt names: they read the repository, and git is read-only.
READ_ONLY_GIT: tuple[str, ...] = ("git status", "git diff", "git log", "git show")

# The environment variables a child process (the agent, a gate) may inherit.
ENV_ALLOWED = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "LANG",
        "TMPDIR",
        "TMP",
        "TEMP",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS",
        "CLAUDE_CONFIG_DIR",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "NO_PROXY",
        "https_proxy",
        "http_proxy",
        "no_proxy",
        # A corporate proxy's CA, so Claude Code can reach the API through it.
        "NODE_EXTRA_CA_CERTS",
        "SSL_CERT_FILE",
    }
)
ENV_ALLOWED_WINDOWS = frozenset(
    {"SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "COMSPEC", "PATHEXT"}
)
ENV_ALLOWED_PREFIXES = ("LC_",)

# Set for every such child, so a command only a person may run can refuse inside a run.
IN_RUN_VAR = "SPOOLHQ_IN_RUN"


def allowed_env(
    parent: Mapping[str, str], *, platform: str, extra: Collection[str] = ()
) -> dict[str, str]:
    """The variables of ``parent`` on the allowlist (plus ``extra``), and IN_RUN_VAR."""
    windows = platform == "win32"
    allowed = ENV_ALLOWED | ENV_ALLOWED_WINDOWS if windows else ENV_ALLOWED
    env = {IN_RUN_VAR: "1"}
    for name, value in parent.items():
        key = name.upper() if windows else name  # Windows names ignore case
        if key in allowed or key in extra or key.startswith(ENV_ALLOWED_PREFIXES):
            env[name] = value
    return env

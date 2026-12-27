"""The paths a sandboxed command may not read, shared by ``services/agents`` and
``services/gates``. They live in ``core`` because neither may import another service.
"""

from collections.abc import Mapping
from pathlib import Path

from spoolhq.core.auth import token_path

CARGO_LOGINS = ("credentials.toml", "credentials")
"""Where cargo keeps a registry login, inside its ``CARGO_HOME`` (T128)."""

CREDENTIAL_PATHS: tuple[str, ...] = (
    "~/.ssh",
    "~/.aws",
    "~/.config/gh",
    "~/.gnupg",
    "~/.netrc",
    "~/.docker/config.json",
    "~/.kube",
    "~/.config/gcloud",
    "~/.azure",
    "~/.okta",
    "~/.vault-token",
    "~/.terraform.d/credentials.tfrc.json",
    "~/.terraformrc",
    "~/.git-credentials",
    "~/.config/git/credentials",
    "~/.npmrc",
    "~/.pypirc",
    "~/.local/share/keyrings",
    *(f"~/.cargo/{name}" for name in CARGO_LOGINS),
    # Claude Code's own login, settings and other projects' transcripts. Only the
    # agent's commands are denied them; the claude process itself still reads them.
    "~/.claude",
    "~/.claude.json",
)
"""Files no sandboxed command, the agent's or a gate's, may read; the SpoolHQ home is added."""

GATE_DENIED_PATHS: tuple[str, ...] = (
    "~/.codex",
    "~/.mozilla",
    "~/.thunderbird",
    "~/.config/google-chrome",
    "~/.config/chromium",
    "~/.config/BraveSoftware",
    "~/.password-store",
    "~/.bash_history",
    "~/.zsh_history",
    "~/.local/share/fish",
)
"""Denied to the gates as well: unlike the agent's commands, some of them have network."""


def tool_logins(homes: Mapping[str, Path]) -> tuple[Path, ...]:
    """The files in the tool folders ``homes`` (variable -> folder) that can hold a login."""
    cargo = homes.get("CARGO_HOME")
    return () if cargo is None else tuple(cargo / name for name in CARGO_LOGINS)


def home_denials(home: Path, worktree: Path) -> tuple[str, ...]:
    """The SpoolHQ home paths the sandbox denies reads of.

    Normally the home folder itself. Worktrees live inside it by default
    (``<home>/worktrees/<project>/<ticket>``), and denying the whole folder would deny
    the worktree too; then it is the token file plus everything in the home except
    the folders on the way down to the worktree.
    """
    home, worktree = home.resolve(), worktree.resolve()
    if not worktree.is_relative_to(home):
        return (str(home),)
    return tuple(dict.fromkeys((str(token_path(home)), *denials_except(home, worktree))))


def denials_except(folder: Path, keep: Path) -> tuple[str, ...]:
    """Everything in ``folder`` except the folders on the way down to ``keep`` (which
    must be inside it), so a sandbox can deny the rest while ``keep`` stays reachable.

    shortcut: entries created after the run starts aren't denied; fine while the
    folders it is used on only gain files the agent may see, revisit otherwise.
    """
    denied: list[str] = []
    current = folder
    for part in keep.relative_to(folder).parts:
        if current.is_dir():
            # bwrap can't mount over a symlink; its target is denied (or not) on its own.
            denied += [
                str(entry)
                for entry in sorted(current.iterdir())
                if entry.name != part and not entry.is_symlink()
            ]
        current = current / part
    return tuple(denied)

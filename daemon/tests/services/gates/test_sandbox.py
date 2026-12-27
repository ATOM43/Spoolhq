"""The gate sandbox's arguments and environment, on every OS: no ``bwrap`` is started."""

import os
from pathlib import Path

import pytest

from spoolhq.services.gates import Bubblewrap, SandboxError, Unsandboxed, gate_cache, gate_env
from spoolhq.services.gates.sandbox import ISOLATE

SYMLINKS = pytest.mark.skipif(os.name == "nt", reason="needs symlinks")


@pytest.fixture
def user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The user's home folder, empty."""
    folder = tmp_path.resolve() / "user"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))  # what Windows expands ~ to
    return folder


@pytest.fixture
def worktree(user: Path) -> Path:
    folder = user / "wt"
    folder.mkdir()
    return folder


def pairs(args: list[str]) -> list[tuple[str, str]]:
    """Each mount as (option, path in the sandbox), in order."""
    found = []
    for i, arg in enumerate(args):
        if arg in ("--ro-bind", "--bind"):
            found.append((arg, args[i + 2]))
        elif arg == "--tmpfs":
            found.append((arg, args[i + 1]))
    return found


@pytest.mark.parametrize("network", [False, True])
def test_the_exact_arguments(user: Path, worktree: Path, tmp_path: Path, network: bool) -> None:
    home, data, tmp = user / ".spoolhq", tmp_path.resolve() / "data", tmp_path.resolve() / "t"
    for folder in (home, user / ".ssh", user / "extra", worktree / ".git", data, tmp):
        folder.mkdir()
    (user / ".npmrc").write_text("fake", encoding="utf-8")
    sandbox = Bubblewrap(
        home,
        user / "cache",
        write_paths=(Path("~/extra"),),
        read_paths=(Path("~/.npmrc"), Path("~/.pypirc")),  # the second doesn't exist
    )
    args = sandbox.arguments(worktree, {"SPOOLHQ_DATA_DIR": str(data)}, tmp, network=network)
    npmrc, wt = str(user / ".npmrc"), str(worktree)
    assert args == [
        *("--die-with-parent", "--unshare-user", "--unshare-pid", "--unshare-ipc"),
        *("--unshare-uts", "--unshare-cgroup-try", "--cap-drop", "ALL"),
        *([] if network else ["--unshare-net"]),
        *("--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"),
        *("--tmpfs", "/run", "--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve"),
        *("--bind", str(tmp), "/tmp"),  # noqa: S108
        *("--tmpfs", str(user / ".ssh")),
        *("--ro-bind", "/dev/null", npmrc),
        *("--tmpfs", str(home)),
        *("--ro-bind", npmrc, npmrc),
        *("--bind", str(user / "cache"), str(user / "cache")),
        *("--bind", wt, wt),
        *("--bind", str(user / "extra"), str(user / "extra")),
        *("--bind", str(data), str(data)),
        *("--ro-bind", str(worktree / ".git"), str(worktree / ".git")),
        *("--chdir", wt, "--"),
    ]
    assert "--new-session" not in ISOLATE  # the group's SIGTERM must reach the command


def test_the_git_file_of_a_linked_worktree_is_mounted_after_it(user: Path, worktree: Path) -> None:
    (worktree / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")
    mounts = pairs(Bubblewrap(user / "h", user / "c").arguments(worktree, {}, user, network=False))
    git = mounts.index(("--ro-bind", str(worktree / ".git")))
    assert git > mounts.index(("--bind", str(worktree)))
    assert git == len(mounts) - 1


@SYMLINKS
def test_symlinks_are_denied_at_their_target_and_a_linked_git_is_refused(
    user: Path, worktree: Path
) -> None:
    (user / "dotfiles").mkdir()
    target = user / "dotfiles" / "netrc"
    target.write_text("fake", encoding="utf-8")
    (user / ".netrc").symlink_to(target)
    sandbox = Bubblewrap(user / "h", user / "c")
    args = sandbox.arguments(worktree, {}, user, network=False)
    assert args[args.index(str(target)) - 2 :][:2] == ["--ro-bind", "/dev/null"]
    assert str(user / ".netrc") not in args

    (worktree / ".git").symlink_to(user / "dotfiles")
    with pytest.raises(SandboxError, match="symlink"):
        sandbox.arguments(worktree, {}, user, network=False)


def test_a_worktree_in_the_spoolhq_home_stays_writable_and_the_token_is_denied(user: Path) -> None:
    home = user / ".spoolhq"
    worktree = home / "worktrees" / "demo" / "T01"
    worktree.mkdir(parents=True)
    (home / "token").write_text("fake", encoding="utf-8")
    args = Bubblewrap(home, user / "c").arguments(worktree, {}, user, network=False)
    assert args[args.index(str(home / "token")) - 2 :][:2] == ["--ro-bind", "/dev/null"]
    assert ("--bind", str(worktree)) in pairs(args)
    assert ("--tmpfs", str(home)) not in pairs(args)


def test_a_cargo_login_is_denied_at_home_and_in_the_cache_after_its_mount(
    user: Path, worktree: Path
) -> None:
    cargo = user / "c" / "data" / "cargo"
    for folder in (user / ".cargo", cargo):
        folder.mkdir(parents=True)
        for name in ("credentials.toml", "credentials"):
            (folder / name).write_text("fake", encoding="utf-8")
    sandbox = Bubblewrap(user / "h", user / "c")
    args = sandbox.arguments(worktree, {}, user, network=False)
    mounts = pairs(args)
    cache = mounts.index(("--bind", str(user / "c")))
    for path in (cargo / "credentials.toml", cargo / "credentials"):
        assert args[args.index(str(path)) - 2 :][:2] == ["--ro-bind", "/dev/null"]
        assert mounts.index(("--ro-bind", str(path))) > cache  # the later mount wins
    assert ("--ro-bind", str(user / ".cargo" / "credentials.toml")) in mounts
    assert ("--ro-bind", str(user / ".cargo" / "credentials")) in mounts


@pytest.mark.parametrize(
    "name",
    [
        ".config/gcloud",
        ".azure",
        ".okta",
        ".vault-token",
        ".terraform.d/credentials.tfrc.json",
        ".terraformrc",
    ],
)
def test_cloud_logins_are_denied_unless_the_project_allows_one(
    user: Path, worktree: Path, name: str
) -> None:
    login = user / name
    login.parent.mkdir(parents=True, exist_ok=True)
    login.write_text("fake", encoding="utf-8")
    sandbox = Bubblewrap(user / "h", user / "c")
    args = sandbox.arguments(worktree, {}, user, network=False)
    assert args[args.index(str(login)) - 2 :][:2] == ["--ro-bind", "/dev/null"]
    allowed = Bubblewrap(user / "h", user / "c", read_paths=(Path(f"~/{name}"),))
    args = allowed.arguments(worktree, {}, user, network=False)
    last = len(args) - 1 - args[::-1].index(str(login))  # the later mount wins
    assert args[last - 2 : last] == ["--ro-bind", str(login)]


def test_a_worktree_that_holds_a_denied_path_is_refused(user: Path) -> None:
    (user / ".ssh").mkdir()
    with pytest.raises(SandboxError, match=r"contains .*\.ssh, which a gate may not read"):
        Bubblewrap(user / "h", user / "c").arguments(user, {}, user, network=False)


def test_the_environment_and_a_configured_claude_folder(user: Path, worktree: Path) -> None:
    config = user / "claude-config"
    config.mkdir()
    parent = {
        "PATH": "/usr/bin",
        "HOME": str(user),
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1/bus",
        "XDG_RUNTIME_DIR": "/run/user/1",
        "CLAUDE_CONFIG_DIR": str(config),
        "XDG_DATA_HOME": "/elsewhere",
        "TMPDIR": "/elsewhere",
    }
    env = gate_env(parent, platform="linux")
    cache = user / "c"
    sandbox = Bubblewrap(user / "h", cache)
    assert sandbox.environment(env) == {
        **{k: v for k, v in env.items() if k in ("PATH", "HOME", "CI", "NO_COLOR", "TZ")},
        **{k: env[k] for k in ("FORCE_COLOR", "PY_COLORS", "SPOOLHQ_IN_RUN")},
        **dict.fromkeys(("TMPDIR", "TMP", "TEMP"), "/tmp"),  # noqa: S108
        "GIT_OPTIONAL_LOCKS": "0",
        "XDG_CACHE_HOME": str(cache / "cache"),
        "XDG_DATA_HOME": str(cache / "data"),
        "XDG_STATE_HOME": str(cache / "state"),
        "PNPM_HOME": str(cache / "data" / "pnpm"),
        "npm_config_cache": str(cache / "cache" / "npm"),
        "CARGO_HOME": str(cache / "data" / "cargo"),
        "GOMODCACHE": str(cache / "data" / "gomod"),
        "GRADLE_USER_HOME": str(cache / "data" / "gradle"),
    }
    assert ("--tmpfs", str(config)) in pairs(sandbox.arguments(worktree, env, user, network=False))


def test_the_cache_folder_and_which_gates_have_the_network(
    user: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    assert gate_cache("demo") == Path.home() / ".cache" / "spoolhq" / "gates" / "demo"
    monkeypatch.setenv("XDG_CACHE_HOME", str(user / "xdg"))
    assert gate_cache("demo") == user / "xdg" / "spoolhq" / "gates" / "demo"
    sandbox = Bubblewrap(user, user, network=frozenset({"test"}))
    gates = ("install", "format", "lint", "test", "smoke")
    assert [gate for gate in gates if sandbox.allows_network(gate)] == ["install", "test"]


def test_unsandboxed_changes_nothing_and_says_why(worktree: Path) -> None:
    sandbox = Unsandboxed("a reason")
    with sandbox.wrap(["x"], cwd=worktree, env={"A": "1"}, network=False) as wrapped:
        assert wrapped == (["x"], {"A": "1"})
    assert sandbox.record() == {"kind": "none", "reason": "a reason"}
    assert sandbox.problem(worktree) is None

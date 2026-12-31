"""What the sandboxes of ``services/gates`` and ``services/codegraph`` say about ``bwrap``;
neither may import the other."""

HINT = (
    "Install bubblewrap: `sudo dnf install bubblewrap` on Fedora, `sudo apt install bubblewrap` "
    "on Debian or Ubuntu. Ubuntu 24.04 also needs an AppArmor profile that lets `bwrap` create "
    "user namespaces"
)

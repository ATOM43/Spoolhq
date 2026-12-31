### T162 · SpoolHQ brings Graphify

Graphify is always there before an existing code base is analysed. *Depends on: T140, T163 · 3 h*

- SpoolHQ downloads its own copy once, on first use: the tested version, every file checked against a checksum that comes with SpoolHQ. A new SpoolHQ release may name a newer version, which is fetched before the next analysis; the old one stays until the new one works. A Graphify that the user installed is never changed. It runs in the sandbox. When the download or Graphify itself fails, the analysis goes on without the map and says so. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- The packaged app has no Python. So Graphify is one standalone program for each system, built by a workflow of ours and attached to a GitHub release, with the licence texts of its packages. SpoolHQ's code holds the address, size and SHA-256 of each.
- A development checkout uses the same program. `spool agents` and the app say which version is there.

Done when:

- [ ] The first analysis downloads Graphify once and checks every file; a wrong checksum is refused, and a Graphify that the user installed is unchanged
- [ ] When the download or Graphify fails, the analysis goes on without the map and says so
- [ ] The packaged app and a development checkout use the same program on Linux, macOS and Windows, and `spool agents` and the app name its version
- [ ] The release has the licence texts of the program's packages
- [ ] `just lint` and `just test` pass locally, and the work is pushed

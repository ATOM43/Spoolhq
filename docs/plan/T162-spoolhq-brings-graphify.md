### T162 · SpoolHQ brings Graphify

SpoolHQ downloads its own Graphify once, when it is first needed. *Depends on: T140, T163 · 3 h*

- **The build**, in `tools/graphify/`: the start script, a `pyproject.toml` with `graphifyy==0.9.92` and an exactly pinned PyInstaller, a `uv.lock`, and a build script with argument lists. ([design](../design/open-project-and-the-plan-in-the-repository.md))
  - A workflow `graphify.yml`, started only by hand, with the input `revision` (a number, default 1), builds one program for each of the four systems of `release.yml`, on the same runners and from the lock file only.
  - Each build is tested before it counts: on small committed files in several languages, the graph and the report are the same as those of the unpacked Graphify from the same lock file. It runs with an empty environment.
  - The last job makes the release `graphify-0.9.92-<revision>`: the programs as `graphify-<target triple>` (`.exe` on Windows), `SHA256SUMS`, and `LICENSES.txt` with the licence texts of all packages, Python and PyInstaller's start program. The text for `tree-sitter-groovy` comes from its own repository at that version and is committed. A package without a text fails the build.
  - The release is a pre-release and explicitly not the latest, since the app's updater reads the latest one. When the tag exists, the workflow fails: a published file is never replaced. Only this job may write to the repository.
  - A system whose build fails has no program. Then the others are published, and SpoolHQ says "no code map on this system yet".
- **What SpoolHQ knows.** A table in `services/codegraph/program.py`: for each system the address, the size and the SHA-256, with version and revision. No other address is possible, no setting changes it.
- **The download.**
  - When: at the first map that is wanted. Never at the start of SpoolHQ, never with `context.code_map_chars: 0`.
  - Where to: `<SpoolHQ home>/tools/graphify/<version>-<revision>/`, readable and executable only for the user.
  - How: `httpx` over HTTPS, without any login; redirects only to HTTPS addresses of `github.com` and `*.githubusercontent.com`; it stops when more bytes come than expected; then size and SHA-256; then it is moved into place in one step. A lock lets only one download run for all projects, and others wait for it.
  - At most 5 minutes in all. After a failure the same run or planning doesn't try again; the next one does.
  - Before every map the SHA-256 is checked again. A changed file is removed and fetched anew once.
  - A new version is fetched beside the old one. When it can't be fetched, the old one is used if it is still intact. Older ones are removed after the first map with the new one.
  - Cancel, pause and shutdown stop it.
- **Running it.**
  - Only this program is used. A `graphify` on the `PATH` is neither used nor changed.
  - On Linux always in a sandbox of its own. It sees only `/usr`, the code read-only, its own output folder and the program, and has no network. Paths that a system lacks or has in another form are handled, for example `/lib64`. Without `bwrap` there is no map, with that reason. The project's switch for the gates' sandbox doesn't change this.
  - On macOS and Windows it runs with the small environment of today. The docs say so and name T119.
  - The first full map may take 10 minutes, an update 2 minutes.
- **Saying so.**
  - While it downloads: "getting Graphify 0.9.92 (41 MB), once"; while it maps: "mapping the code". Both show where the run, the planning or `spool review` shows its current step.
  - Without a map there is one line in the run's events or the plan's log, with the reason: "no code map: Graphify couldn't be downloaded (…)". The app shows it like other notes. The work goes on.
  - `spool agents` and the app's Settings say one of: "Graphify 0.9.92 · ready", "Graphify 0.9.92 · is downloaded when it is first needed (41 MB)", "Graphify · not available on this system". The API gives it as fields.
  - The hint to install Graphify in the form for an existing repository goes away.
- **Two leftovers of T163**, in their own commit: the toast "Project created" doesn't cover "Open project", and what lies over "Push to origin" in the form for an existing repository is found, and fixed if something does.

Done when:

- [x] The first map downloads Graphify once and checks it; a wrong sum is never started, and a Graphify that the user installed is untouched
- [x] Without a download or after an error the work goes on without a map and says why
- [x] On Linux it sees nothing but the code and has no network
- [x] The release has the programs, their sums and all licence texts, and is not GitHub's latest one
- [x] `spool agents` and the app name the version and the state
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- **What changed.** SpoolHQ has a table of its own Graphify programs and downloads the one for its system at the first map, checked by size and SHA-256 before every use. On Linux it runs in a sandbox that shows it the code and nothing else. The run, the planning and `spool review` say what it does, and why there is no map. `spool agents`, the API and Settings give its state; the hint to install it is gone.
- **The release** is [graphify-0.9.92-2](https://github.com/ATOM43/Spoolhq/releases/tag/graphify-0.9.92-2), with all four systems. Revision 1 has no Windows program: the check there had no home folder.
- **Measured** with the published program on SpoolHQ's own repository, on a small Linux machine: download 4 s, full map 25 s, update 21 s, 18,408 nodes.
- **"Push to origin".** Nothing lies over it. Its centre was below the visible part of the scrolling dialog, and the test driver doesn't scroll. No change.
- **Different from the plan.** The texts say 44 MB, not 41 (960). `tree-sitter-groovy` has no licence text in its repository (957).
- **Limits.** `LICENSES.txt` has Python's own licence, but no separate texts of the libraries that its build links in, such as OpenSSL (T161). The Mac programs were built and checked on macOS 26 only. The download, the lock and the run without a sandbox were not tried by hand on macOS or Windows; the tests cover them there every night.
- **Decisions** 955–960.

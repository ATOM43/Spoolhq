### T140 · Open project

One entry for new, existing and shared projects. *Depends on: T138, T139, T157, T159, T160 · 4 h*

- Picking a folder decides which of the three it is. The choice "Keep the plan only on this machine" is there, with a note for public repositories. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- A repository that has a plan opens with it. Until then only `spool init` can do that.
- The first commit of a newly created project is pushed when a remote is set. Today its tickets block until the user pushes once.
- Graphify is always there before an existing code base is analysed. SpoolHQ downloads its own copy once, on first use: the tested version, every file checked against a checksum that comes with SpoolHQ. A new SpoolHQ release may name a newer version, which is fetched before the next analysis; the old one stays until the new one works. A Graphify that the user installed is never changed. It runs in the sandbox. When the download or Graphify itself fails, the analysis goes on without the map and says so.

Done when:

- [ ] An empty folder, a folder with code and a folder with `.spoolhq/` each lead to the right next step
- [ ] Opening a folder that is already a project goes to it
- [ ] The first analysis downloads Graphify once and checks every file; a wrong checksum is refused, and a Graphify that the user installed is unchanged
- [ ] When the download or Graphify fails, the analysis goes on without the map and says so
- [ ] `just lint` and `just test` pass locally, and the work is pushed

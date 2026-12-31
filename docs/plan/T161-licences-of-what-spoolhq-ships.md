### T161 · Licences of what SpoolHQ ships

Everything in the installer may be shipped, and says under which licence. *Depends on: — · 2.5 h*

- **No GPL package.** `jinja2-ansible-filters` (GPL-3.0) comes in through Copier, and `scripts/build_sidecar.py` puts it into the installer. A small module of our own replaces it, and the package is no longer installed or shipped. Only three filters are needed: `to_nice_yaml` and `regex_search` in our template, `to_json` in Copier. Tried with a stand-in: the template and creation tests pass, and the generated project is byte for byte the same.
- Someone's own template that uses another of its filters gets a message that names the filter.
- The installer and the app contain the licence texts of everything they ship, fonts included.
- `just lint` fails on a dependency whose licence isn't on an allowed list.
- The system libraries in the AppImage are checked.

Done when:

- [ ] `jinja2-ansible-filters` is neither installed nor in the installer, and a generated project is byte for byte the same as before
- [ ] A template that uses a missing filter fails with a message that names it
- [ ] The licence texts of all shipped packages and fonts are in the installer and in the app
- [ ] A dependency with a licence that isn't allowed fails `just lint`
- [ ] The licences of the AppImage's system libraries are written down
- [ ] `just lint` and `just test` pass locally, and the work is pushed

### T01 · Repository and tooling

The repo every later ticket builds on, open source from the first commit. *Depends on: nothing · 2 h*

- Monorepo: `daemon/` (Python), `desktop/` (Tauri + React), `templates/`, `docs/`, `README.md`, `DECISIONS.md`, `LICENSE` (Apache-2.0).
- Python: uv, ruff, mypy, pytest. TypeScript: pnpm, ESLint, Prettier, Vitest.
- A `justfile` with `install`, `dev`, `test`, `lint`.
- GitHub Actions running lint and tests on Linux, macOS and Windows.
- `CONTRIBUTING.md` and issue templates.

Done when:

- [ ] `just install && just test` passes on a clean clone
- [ ] CI is green on all three operating systems

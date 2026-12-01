### T02 · Daemon and CLI scaffold

A daemon that starts and answers, and a CLI that talks to it. *Depends on: T01 · 1.5 h*

- FastAPI app with `GET /api/health`; settings from `~/.orch/config.toml` and environment variables.
- Typer CLI `orch` with `orch serve` and `orch version`; other commands call the daemon's API.
- Binds to 127.0.0.1 only and requires a random token stored in the config folder.
- Structured logs in `~/.orch/logs/`.

Done when:

- [ ] `orch serve` starts the API and `/docs` shows it
- [ ] A request without the token is rejected

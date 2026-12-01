### T02 · Daemon and CLI scaffold

A daemon that starts and answers, and a CLI that talks to it. *Depends on: T01 · 1.5 h*

- FastAPI app with `GET /api/health`; settings from `~/.orch/config.toml` and environment variables.
- Typer CLI `orch` with `orch serve` and `orch version`; other commands call the daemon's API.
- Binds to 127.0.0.1 only and requires a random token stored in the config folder.
- Structured logs in `~/.orch/logs/`.

Done when:

- [ ] `orch serve` starts the API and `/docs` shows it
- [ ] A request without the token is rejected

## Progress

## T02 · Daemon and CLI scaffold

- `spoolhq.config`: home folder `~/.spoolhq/` (or `SPOOLHQ_HOME`), settings from `config.toml` then `SPOOLHQ_*` env (`host` fixed to 127.0.0.1, `port` 8765, `log_level` INFO); errors name the field and its source.
- `spoolhq.auth`: token from `secrets.token_urlsafe(32)` in `~/.spoolhq/token` (0600, folder 0700), created once and reused.
- `spoolhq.api`: `create_app(settings)` with `GET /api/health` (public) and `GET /api/version` (token). `LocalOnlyMiddleware` rejects foreign `Host` headers (400) and untokened `/api/*` calls (401). `/docs` and `/openapi.json` are served.
- `spoolhq.logs`: JSON-lines logging to `~/.spoolhq/logs/daemon.log` (rotating 10 MB × 5), uvicorn routed through it, plain text on stderr when interactive, token redacted.
- `spoolhq.cli`: Typer app `spool` with `serve [--port]` and `version`; `ApiClient` (httpx) reads the port from settings and the token from the token file. Also runnable as `python -m spoolhq`.
- `just dev` runs `spool serve`.
- Tests cover health, auth, Host check, token file, config precedence and errors, host refusal, log format, the CLI without a daemon, and an integration test (`-m integration`) that starts the real server in a subprocess.

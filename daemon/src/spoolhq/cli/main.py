"""The `spool` command."""

import json
import logging
import os
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import Annotated

import typer
import uvicorn
from pydantic import ValidationError

import spoolhq
from spoolhq.api import create_app
from spoolhq.cli.agents import agents_command
from spoolhq.cli.audit import audit_app
from spoolhq.cli.client import ApiClient, ApiError, DaemonNotRunning
from spoolhq.cli.common import fail as _fail
from spoolhq.cli.common import settings as _settings
from spoolhq.cli.context import context_app
from spoolhq.cli.coverage import coverage_app
from spoolhq.cli.endpoints import endpoints_app
from spoolhq.cli.feature import bug_app, feature_app
from spoolhq.cli.gates import gates_app
from spoolhq.cli.github import github_app, secrets_app
from spoolhq.cli.plan import plan_app
from spoolhq.cli.project import project_app
from spoolhq.cli.prompt import prompt_app
from spoolhq.cli.review import review_command
from spoolhq.cli.run import run_app
from spoolhq.cli.runs import runs_app
from spoolhq.cli.templates import templates_app
from spoolhq.cli.tickets import tickets_app
from spoolhq.cli.tracker import tracker_app
from spoolhq.cli.worktrees import worktrees_app
from spoolhq.core.auth import load_or_create_token, token_path
from spoolhq.core.config import Settings, ensure_home, home_dir
from spoolhq.core.daemon_lock import DaemonAlreadyRunning, acquire_daemon_lock
from spoolhq.core.logs import configure_logging
from spoolhq.core.search_path import extend_process_path
from spoolhq.services.creation import (
    Checked,
    CreateProject,
    CreationError,
    Job,
    Local,
    Runner,
    StackCommands,
    check_request,
)
from spoolhq.services.creation.inspect import branch_notice, committed_notes_home
from spoolhq.services.creation.request import MergePreset, Source, has_plan
from spoolhq.services.github import github_token
from spoolhq.services.notes import KEPT_IN_OWN_DIR, ROOT
from spoolhq.services.projects import load_project, open_plan, run_data_dir
from spoolhq.services.projects.errors import move_command
from spoolhq.services.projects.open_move import Place
from spoolhq.services.projects.workspace import REPO_NOTES
from spoolhq.services.runloop import Agents
from spoolhq.services.stack import no_commands_reason
from spoolhq.services.templates import TemplateError, load_contract, open_template

app = typer.Typer(
    name="spool",
    help="SpoolHQ: turn a spec into tickets and have a coding agent implement them.",
    no_args_is_help=True,
    add_completion=False,
)

app.add_typer(project_app)
app.add_typer(tickets_app)
app.add_typer(plan_app)
app.add_typer(feature_app)
app.add_typer(bug_app)
app.add_typer(context_app)
app.add_typer(audit_app)
app.add_typer(prompt_app)
app.add_typer(gates_app)
app.add_typer(runs_app)
app.add_typer(run_app)
app.add_typer(coverage_app)
app.add_typer(worktrees_app)
app.add_typer(templates_app)
app.add_typer(github_app)
app.add_typer(tracker_app)
app.add_typer(secrets_app)
app.add_typer(endpoints_app)
app.command("agents")(agents_command)
app.command("review")(review_command)

logger = logging.getLogger("spoolhq.daemon")


@app.command()
def serve() -> None:
    """Start the daemon on 127.0.0.1 (the port comes from SPOOLHQ_PORT or config.toml)."""
    settings = _settings()
    fake = _dev_fake_runner()
    extend_process_path(settings.extra_path, sys.platform)
    home = ensure_home()
    try:
        # Held until the daemon exits: startup recovery must never run while another
        # daemon has live runs.
        lock = acquire_daemon_lock(home)
    except DaemonAlreadyRunning as exc:
        _fail(f"error: {exc}")
    with lock:
        _serve(settings, home, fake)


FAKE_RUNNER_ENV = "SPOOLHQ_DEV_FAKE_RUNNER"
FAKE_RUNNER_REFUSED = f"{FAKE_RUNNER_ENV} is for development only"


def _dev_fake_runner() -> tuple[str, Agents] | None:
    """The scenario and agents of ``SPOOLHQ_DEV_FAKE_RUNNER``, read once at start; exits
    in a packaged (frozen) build or for an unknown scenario."""
    scenario = os.environ.get(FAKE_RUNNER_ENV)
    if not scenario:
        return None
    if getattr(sys, "frozen", False):
        _fail(f"error: {FAKE_RUNNER_REFUSED}")
    # Imported only here: packaged builds leave spoolhq.devtools out.
    from spoolhq.devtools import SCENARIOS, dev_agents

    if scenario not in SCENARIOS:
        known = ", ".join(SCENARIOS)
        _fail(f"error: {FAKE_RUNNER_REFUSED}; unknown scenario {scenario!r} (known: {known})")
    return scenario, dev_agents(scenario)


def _serve(settings: Settings, home: Path, fake: tuple[str, Agents] | None = None) -> None:
    token = load_or_create_token(home)
    secrets = [token, *filter(None, [github_token()])]
    log_file = configure_logging(home / "logs", settings.log_level, redact=secrets)

    base_url = f"http://{settings.host}:{settings.port}"
    typer.echo(f"SpoolHQ daemon on {base_url}")
    typer.echo(f"API docs: {base_url}/docs")
    typer.echo(f"Token: {token_path(home)}  Logs: {log_file}")
    logger.info("starting daemon", extra={"host": settings.host, "port": settings.port})

    if fake is not None:
        logger.warning("Fake runner active: %s", fake[0])
    app = create_app(
        settings,
        token=token,
        agents=fake[1] if fake else None,
        fake_runner=fake[0] if fake else None,
    )
    config = uvicorn.Config(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,
        log_level=settings.log_level.lower(),
        proxy_headers=False,
        server_header=False,
    )
    server = _Server(config, app.state.streams.close_all)
    app.state.request_exit = server.request_exit
    server.run()


class _Server(uvicorn.Server):
    """Closes the event streams with 1001 when asked to stop, before uvicorn's own
    shutdown would close them as a restart (1012)."""

    def __init__(self, config: uvicorn.Config, close_streams: Callable[[], None]) -> None:
        super().__init__(config)
        self._close_streams = close_streams

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self._close_streams()
        super().handle_exit(sig, frame)

    def request_exit(self) -> None:
        """Stop as on SIGTERM, but exit 0: ``handle_exit`` would record the signal and
        uvicorn re-raises recorded signals once stopped. The answer in flight is sent."""
        self._close_streams()
        self.should_exit = True


@app.command("egress-probe", hidden=True)
def egress_probe() -> None:
    """Run inside an agent's sandbox by the daemon: try to reach the network, print JSON."""
    from spoolhq.services.agents.egress import probe

    typer.echo(json.dumps(probe()))


@app.command()
def version() -> None:
    """Print the CLI's version and, if it is running, the daemon's."""
    typer.echo(f"spool {spoolhq.__version__}")
    settings = _settings()
    try:
        with ApiClient.from_settings(settings) as client:
            typer.echo(f"daemon {client.version()}")
    except DaemonNotRunning:
        typer.echo("daemon not running (start it with `spool serve`)")
    except ApiError as exc:
        _fail(f"error: {exc}")


CommandOption = Annotated[
    str | None, typer.Option(help="Stack command; optional, but tickets need --test.")
]


@app.command()
def init(
    name: Annotated[str, typer.Argument(help="Project name: lowercase letters, digits, hyphens.")],
    repo: Annotated[
        Path,
        typer.Option(
            help="The existing git repository; for a template or empty repo, a new or empty folder."
        ),
    ],
    source: Annotated[
        Source | None,
        typer.Option(
            help="template, existing, empty or plan (default: template with --template, plan "
            "for a repository that has a SpoolHQ plan)."
        ),
    ] = None,
    template: Annotated[
        str | None,
        typer.Option(help="A built-in template (spool templates list), a folder or a git URL."),
    ] = None,
    template_ref: Annotated[
        str | None, typer.Option(help="Branch, tag or commit of a git template.")
    ] = None,
    branch: Annotated[
        str | None,
        typer.Option(help="First branch of a template or empty repo (default: main)."),
    ] = None,
    install: CommandOption = None,
    lint: CommandOption = None,
    test: CommandOption = None,
    remote: Annotated[
        str | None, typer.Option(help="GitHub URL of the repository (optional).")
    ] = None,
    merge_preset: Annotated[
        MergePreset | None,
        typer.Option(
            help="When a ticket needs you before it merges (default: direct_unless_risky)."
        ),
    ] = None,
    clickup_list: Annotated[
        str | None, typer.Option(help="ClickUp list id to sync tickets with (optional).")
    ] = None,
    plan: Annotated[
        Place | None,
        typer.Option(
            help="Where the plan goes: repository, for everyone who can read it, or machine "
            "(default: repository)."
        ),
    ] = None,
) -> None:
    """Create a project: generate its repo from a template, use an existing git
    repository or start an empty one, check the stack commands and make the first
    commit. A failed step undoes what was created, except for an existing repository:
    its commands are checked last, and one that fails is only reported. Same service as
    POST /api/projects,
    which takes built-in templates only; a folder or URL template passes the same
    Copier safety check. A repository that has a SpoolHQ plan is opened with it: only
    the settings of this machine are asked for, and nothing runs."""
    settings = _settings()
    if source == "plan" or (
        source in (None, "existing") and has_plan(repo.expanduser().absolute())
    ):
        shared = {
            "--template": template,
            "--template-ref": template_ref,
            "--branch": branch,
            "--install": install,
            "--lint": lint,
            "--test": test,
            "--merge-preset": merge_preset,
            "--plan": plan,
        }
        if given := [option for option, value in shared.items() if value is not None]:
            _fail(f"error: {', '.join(given)}: this repository's SpoolHQ plan sets that")
        return _open(name, repo, remote, clickup_list, settings)
    commands = {"install": install, "lint": lint, "test": test}
    if template is not None and None in commands.values():
        # The template's own commands, unless given: what the app's dialog pre-fills.
        try:
            with open_template(template, template_ref) as found:
                defaults = load_contract(found.root, found.label).commands.gates()
        except TemplateError as exc:
            _fail(f"error: template: {exc}")
        commands = {gate: value or defaults[gate] for gate, value in commands.items()}
    try:
        request = CreateProject(
            name=name,
            source=source or ("template" if template is not None else "existing"),
            repo_path=str(repo.expanduser().absolute()),
            template=template,
            commands=StackCommands(**commands),
            git_remote=remote,
            merge_preset=merge_preset or "direct_unless_risky",
            clickup_list_id=clickup_list,
            plan=plan or "repository",
        )
    except ValidationError as exc:
        _fail("\n".join(f"error: {error['msg']}" for error in exc.errors()))
    checked = _checked(request, settings, Local(template_ref=template_ref, branch=branch))
    if request.source == "existing" and remote is not None:
        if notice := branch_notice(checked.repo, checked.branch):
            typer.echo(notice)
    job = _create(checked, settings)
    workspace = run_data_dir(name, settings.projects_dir)
    typer.echo(f"Created project '{name}' at {workspace}")
    typer.echo(checked.delivery())
    skipped = {step.name: step for step in job.steps if step.state == "skipped"}
    if stayed := skipped.get("plan"):
        typer.echo(f"The plan stays on this machine: {stayed.message}")
        typer.echo(f"To move it later: {move_command(name, 'repository')}")
    if (checked_last := skipped.get("commands")) and checked_last.message:
        typer.echo(f"note: {checked_last.message}")
        for line in (checked_last.output or "").splitlines():
            typer.echo(f"  {line}")
    if request.source == "existing" and "test" not in checked.commands:
        created = load_project(name, projects_dir=settings.projects_dir)
        typer.echo(f"note: {no_commands_reason(created)}")
    expected: tuple[str, ...] = REPO_NOTES
    if request.source == "existing" and committed_notes_home(checked.repo).own:
        typer.echo(KEPT_IN_OWN_DIR)
        expected = tuple(n for n in REPO_NOTES if n not in (ROOT.progress, ROOT.decisions))
    missing = [note for note in expected if not (checked.repo / note).exists()]
    if missing:
        typer.echo(f"note: {checked.repo} has no {', '.join(missing)} (agents read them there)")
    spec = open_plan(name, projects_dir=settings.projects_dir).spec_place
    typer.echo(f"Next: write your spec in {spec}.")


def _checked(request: CreateProject, settings: Settings, local: Local) -> Checked:
    try:
        return check_request(
            request,
            projects_dir=settings.projects_dir,
            worktrees_dir=settings.worktrees_dir,
            home=home_dir(),
            local=local,
            agents=settings.agents,
        )
    except CreationError as exc:
        _fail(f"error: {exc.field}: {exc.message}")


def _create(checked: Checked, settings: Settings) -> Job:
    """Run the creation job here, and print its steps. Exits when it fails."""
    job = Job.of("cli", checked.request)
    lock, cancel = threading.Lock(), threading.Event()
    Runner(
        job,
        checked,
        projects_dir=settings.projects_dir,
        worktrees_dir=settings.worktrees_dir,
        cancel=cancel,
        lock=lock,
    ).run()
    for step in job.steps:
        typer.echo(f"{step.state:<8} {step.title}")
    if job.state != "succeeded":
        failed = next(step for step in job.steps if step.state == "failed")
        lines = [f"error: {failed.field or failed.name}: {failed.message}"]
        lines += (failed.output or "").splitlines()
        if job.rollback is not None:
            lines += [f"removed {path}" for path in job.rollback.removed]
            lines += [f"error: couldn't remove {path}" for path in job.rollback.left]
        _fail("\n".join(lines))
    return job


def _open(
    name: str, repo: Path, remote: str | None, clickup_list: str | None, settings: Settings
) -> None:
    """``spool init`` for a repository that has a plan."""
    try:
        request = CreateProject(
            name=name,
            source="plan",
            repo_path=str(repo.expanduser().absolute()),
            git_remote=remote,
            clickup_list_id=clickup_list,
        )
    except ValidationError as exc:
        _fail("\n".join(f"error: {error['msg']}" for error in exc.errors()))
    checked = _checked(request, settings, Local())
    _create(checked, settings)
    workspace = run_data_dir(name, settings.projects_dir)
    typer.echo(f"Opened project '{name}' at {workspace}, with the plan in {checked.repo}")
    if remote is None:
        typer.echo(f"Nothing is pushed. Tickets merge into {checked.branch} on this computer.")
    typer.echo("Its commands come from the repository, and nothing runs before you confirm them.")
    typer.echo(f"Next: spool project confirm {name}")


def _force_utf8_streams() -> None:
    """Make stdout and stderr write UTF-8 whatever the console code page.

    Messages contain arrows (``blocked → done``), which a Windows code page such as
    cp1252 cannot encode once output is redirected to a file or pipe. Streams that are
    missing or cannot be reconfigured (replaced by a test harness) are left alone.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        encoding = str(getattr(stream, "encoding", "")).lower().replace("_", "-")
        if encoding in {"utf-8", "utf8"}:
            continue
        try:
            # `errors` is passed on, or reconfigure would reset it to "strict".
            reconfigure(encoding="utf-8", errors=getattr(stream, "errors", None))
        except (ValueError, OSError):
            continue


def main() -> None:
    """Entry point of the `spool` console script and `python -m spoolhq`."""
    _force_utf8_streams()
    app(prog_name="spool")

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, useLocation } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, DaemonError, pickFolder, type Schemas } from "@/shared/api";
import { Toaster } from "@/shared/ui";

import {
  CREATED_TOAST,
  OPENED_TOAST,
  OpenProjectButton,
} from "./OpenProjectButton";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return {
    ...actual,
    api: { GET: vi.fn(), POST: vi.fn() },
    pickFolder: vi.fn(),
  };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
type Folder = Schemas["FolderView"];
type Job = Schemas["JobView"];
type Step = Schemas["StepView"];

const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });
const refusal = (field: string | null, message: string) =>
  new DaemonError({
    kind: "api",
    status: 422,
    code: "validation_error",
    message,
    field,
    etag: null,
    current: null,
  });

const HERE = "/code/demo";
const ORIGIN = "https://github.com/me/demo";
const folder = (kind: Folder["kind"], more: Partial<Folder> = {}): Folder => ({
  kind,
  path: HERE,
  name: "demo",
  projects: [],
  plan: null,
  code: null,
  root: null,
  ...more,
});
const CODE = folder("code", {
  code: {
    branch: "main",
    clean: true,
    dirty: [],
    origin: ORIGIN,
    origin_push_blocked: false,
    commands: { install: "i", lint: "l", test: "t", source: "justfile" },
    agent_settings: [],
    notes_missing: [],
    notes_dir: ".",
    branch_notice: null,
  },
});
const plan = (more: Partial<NonNullable<Folder["plan"]>> = {}) =>
  folder("plan", {
    plan: {
      branch: "main",
      tickets: 31,
      done: 30,
      problem: null,
      dirty: [],
      origin: null,
      origin_push_blocked: false,
      ...more,
    },
  });

const step = (
  name: Step["name"],
  state: Step["state"],
  more: Partial<Step> = {},
): Step => ({
  name,
  title: `Step ${name}`,
  state,
  duration_s: null,
  passed: [],
  failed: [],
  message: null,
  output: null,
  field: null,
  ...more,
});
const job = (
  source: Job["source"],
  state: Job["state"],
  steps: Step[],
  more: Partial<Job> = {},
): Job => ({
  id: "j1",
  project: "demo",
  source,
  state,
  can_cancel: true,
  complete: false,
  steps,
  rollback: null,
  ...more,
});

/** What the daemon says of each path; a function answers when it likes. */
let folders: Record<string, Folder | Error | (() => unknown)>;
let jobReply: Job | Error;

beforeEach(() => {
  vi.resetAllMocks();
  folders = {};
  jobReply = job("existing", "running", [step("workspace", "running")]);
  GET.mockImplementation((path) => {
    switch (path) {
      case "/api/templates":
        return ok([
          {
            name: "fastapi-react",
            description: "A stack.",
            summary: null,
            commands: { install: "ti", lint: "tl", test: "tt" },
          },
        ]);
      case "/api/settings":
        return ok({ projects_dir: "/projects" });
      case "/api/jobs/{job_id}":
        return jobReply instanceof Error
          ? Promise.reject(jobReply)
          : ok(jobReply);
      default:
        return ok({
          backends: [],
          graphify: { state: "unavailable", version: null, size: null },
        });
    }
  });
  POST.mockImplementation((path, init) => {
    if (path === "/api/repos/inspect") {
      const asked = (init as { body: { path: string } }).body.path;
      const answer = folders[asked];
      return typeof answer === "function"
        ? answer()
        : answer instanceof Error
          ? Promise.reject(answer)
          : ok(answer);
    }
    return ok({ job_id: "j1" });
  });
});

function Panel() {
  const location = useLocation();
  return <p>Panel at {location.pathname + location.search}</p>;
}

async function open() {
  const router = createMemoryRouter([
    { path: "/", element: <OpenProjectButton /> },
    { path: "/p/:id", element: <Panel /> },
  ]);
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider router={router} />
      <Toaster />
    </QueryClientProvider>,
  );
  await userEvent.click(button("Open project"));
}

/** In the open dialog, whose button "Open project" is not the one that opened it. */
const button = (name: string | RegExp) =>
  within(dialog() ?? document.body).getByRole("button", { name });
const press = (name: string | RegExp) => userEvent.click(button(name));
const field = () => screen.getByLabelText("Folder");
const nameField = () => screen.findByLabelText("Project name");
const dialog = () => screen.queryByRole("dialog", { name: "Open project" });

async function browse(path: string) {
  vi.mocked(pickFolder).mockResolvedValue(path);
  await press("Browse…");
}

async function openAt(answer: Folder) {
  folders[HERE] = answer;
  await open();
  await browse(HERE);
}

/** What was sent to `POST /api/projects`. */
async function sent() {
  await waitFor(() => {
    expect(POST).toHaveBeenCalledWith("/api/projects", expect.anything());
  });
  const call = POST.mock.calls.findLast(([path]) => path === "/api/projects");
  return (call?.[1] as { body: unknown }).body;
}

/** Escape as the browser does it: `cancel`, then `close` unless that was prevented. */
function escape(name = "Open project") {
  const element = screen.getByRole<HTMLDialogElement>("dialog", { name });
  if (fireEvent(element, new Event("cancel", { cancelable: true }))) {
    act(() => {
      element.close();
    });
  }
}

describe("what a folder leads to", () => {
  const NEW = {
    name: "demo",
    source: "template",
    repo_path: HERE,
    template: "fastapi-react",
    commands: { install: "ti", lint: "tl", test: "tt" },
    git_remote: null,
    merge_preset: "direct_unless_risky",
    clickup_list_id: null,
    plan: "repository",
  };

  it("new: a new project with the folder and name filled in", async () => {
    await openAt(folder("new"));
    expect(await nameField()).toHaveValue("demo");
    expect(screen.getByLabelText("Repo folder")).toHaveValue(HERE);
    expect(
      within(screen.getByRole("radiogroup", { name: "Source" }))
        .getAllByRole("radio")
        .map((tab) => tab.textContent),
    ).toEqual(["Template", "Empty repo"]);
    await screen.findByText("fastapi-react");
    await press("Create project");
    expect(await sent()).toEqual(NEW);
  });

  it("code: an existing repository", async () => {
    await openAt(CODE);
    expect(await nameField()).toHaveValue("demo");
    expect(screen.queryByRole("radiogroup", { name: "Source" })).toBeNull();
    await press("Create project");
    expect(await sent()).toEqual({
      ...NEW,
      source: "existing",
      template: null,
      commands: { install: "i", lint: "l", test: "t" },
    });
  });

  it("plan: only what the plan doesn't set is sent", async () => {
    await openAt(plan());
    expect(await nameField()).toHaveValue("demo");
    await userEvent.type(screen.getByLabelText(/ClickUp list/), "901");
    await press("Open project");
    expect(await sent()).toEqual({
      name: "demo",
      source: "plan",
      repo_path: HERE,
      git_remote: null,
      clickup_list_id: "901",
    });
  });

  it("project: the one there is opens", async () => {
    await openAt(folder("project", { projects: ["mine"] }));
    expect(await screen.findByText("Panel at /p/mine")).toBeVisible();
    expect(dialog()).toBeNull();
  });

  it("project: several are links", async () => {
    await openAt(folder("project", { projects: ["one", "two", "three"] }));
    expect(
      await screen.findByText("SpoolHQ already has projects on this folder"),
    ).toBeVisible();
    expect(screen.getAllByRole("link").map((link) => link.textContent)).toEqual(
      ["one", "two", "three"],
    );
    await userEvent.click(screen.getByRole("link", { name: "two" }));
    expect(await screen.findByText("Panel at /p/two")).toBeVisible();
  });

  it("no_git: the commands to copy, then Check again finds code", async () => {
    await openAt(folder("no_git"));
    expect(
      await screen.findByText(
        "This folder has no commit yet. SpoolHQ needs one to start from.",
      ),
    ).toBeVisible();
    const user = userEvent.setup(); // with a clipboard
    await user.click(button(/^Copy git init/));
    expect(await navigator.clipboard.readText()).toBe(
      'git init\ngit add .\ngit commit -m "Initial commit"',
    );
    expect(POST).toHaveBeenCalledTimes(1); // copying doesn't submit the form
    folders[HERE] = CODE;
    await press("Check again");
    expect(
      await screen.findByRole("region", { name: "Repository" }),
    ).toBeVisible();
  });

  it("inside: the repository's folder is looked at next", async () => {
    folders["/code"] = plan();
    await openAt(folder("inside", { root: "/code" }));
    expect(
      await screen.findByText("This folder is part of the repository /code"),
    ).toBeVisible();
    await press("Open /code");
    expect(
      await screen.findByText("31 tickets, 30 done, on main"),
    ).toBeVisible();
  });

  it("an error is under the field, in the daemon's words", async () => {
    folders["code"] = refusal("path", "Use an absolute path");
    await open();
    await userEvent.type(field(), "code{Enter}");
    await waitFor(() => {
      expect(field()).toHaveAccessibleDescription("Use an absolute path");
    });
    expect(field()).toHaveFocus();
    await userEvent.type(field(), "x");
    expect(screen.queryByText("Use an absolute path")).toBeNull();
  });
});

describe("the first step", () => {
  it("only the second folder counts while the first is looked at", async () => {
    let first: (value: unknown) => void = () => undefined;
    folders["/slow"] = () =>
      new Promise((resolve) => {
        first = resolve;
      });
    folders["/fast"] = folder("no_git", { path: "/fast" });
    await open();
    await browse("/slow");
    expect(screen.getByText("Looking at the folder…")).toBeVisible();
    await browse("/fast");
    expect(await screen.findByText(/has no commit yet/)).toBeVisible();
    await act(async () => {
      first(await ok(CODE));
    });
    expect(field()).toHaveValue("/fast");
    expect(screen.getByText(/has no commit yet/)).toBeVisible();
  });

  it("an answer is dropped once another path is typed", async () => {
    let first: (value: unknown) => void = () => undefined;
    folders["/slow"] = () =>
      new Promise((resolve) => {
        first = resolve;
      });
    await open();
    await browse("/slow");
    await userEvent.type(field(), "er");
    expect(screen.queryByText("Looking at the folder…")).toBeNull();
    await act(async () => {
      first(await ok(CODE));
    });
    expect(field()).toHaveValue("/slower");
  });

  it("Back keeps the folder, and a filled-in name follows the next one", async () => {
    folders["/code/other"] = { ...CODE, name: "other", path: "/code/other" };
    await openAt(CODE);
    await nameField();
    await press("Back");
    expect(field()).toHaveValue(HERE);
    expect(field()).toHaveFocus();
    await browse("/code/other");
    expect(await nameField()).toHaveValue("other");
  });

  it("a typed name stays, whatever folder comes next", async () => {
    folders["/code/other"] = { ...CODE, name: "other", path: "/code/other" };
    await openAt(CODE);
    await userEvent.type(await nameField(), "-mine");
    await press("Back");
    await browse("/code/other");
    expect(await nameField()).toHaveValue("demo-mine");
  });

  it("the name follows the folder of a new project, unless it was typed", async () => {
    folders["/code/next"] = folder("new", { name: "next" });
    folders["/code/last"] = folder("new", { name: "last" });
    await openAt(folder("new"));
    await nameField();
    await browse("/code/next");
    await waitFor(async () => {
      expect(await nameField()).toHaveValue("next");
    });
    await userEvent.type(await nameField(), "-mine");
    await browse("/code/last");
    expect(screen.getByLabelText("Repo folder")).toHaveValue("/code/last");
    expect(await nameField()).toHaveValue("next-mine");
  });

  it("Start a new project fills nothing in", async () => {
    await open();
    await press("Start a new project");
    expect(await nameField()).toHaveValue("");
    expect(screen.getByLabelText("Repo folder")).toHaveValue("");
  });
});

describe("where the plan is", () => {
  const READ =
    "Teammates see the tickets and the spec. In a public repository everyone can read them.";
  const repository = () =>
    screen.getByRole("radio", { name: "In the repository (recommended)" });

  it.each([
    [folder("new"), "", READ],
    [folder("new"), ORIGIN, READ],
    [CODE, "", `${READ} SpoolHQ makes one commit on main.`],
    [CODE, ORIGIN, `${READ} SpoolHQ makes one commit on main and pushes it.`],
  ])(
    "$kind with the remote '%s' says what happens",
    async (at, remote, text) => {
      await openAt(at);
      await nameField();
      await userEvent.click(screen.getByText("More"));
      if (remote) {
        await userEvent.type(screen.getByLabelText(/GitHub remote/), remote);
      }
      expect(repository()).toBeChecked();
      expect(repository()).toHaveAccessibleDescription(text);
      expect(
        screen.queryByText(
          "An empty repository on GitHub. SpoolHQ pushes the first commit to it.",
        ) !== null,
      ).toBe(at.kind === "new");
      const machine = screen.getByRole("radio", {
        name: "Only on this machine",
      });
      expect(machine).toHaveAccessibleDescription(
        "Good for a repository that isn't yours. Nobody else sees the tickets.",
      );
      await userEvent.click(machine);
      await press("Create project");
      expect(await sent()).toMatchObject({
        plan: "machine",
        git_remote: remote || null,
      });
    },
  );
});

describe("a repository with a plan", () => {
  it.each([
    [31, 30, "31 tickets, 30 done, on main"],
    [1, 0, "1 ticket, 0 done, on main"],
    [0, 0, "0 tickets, 0 done, on main"],
  ])("%i tickets", async (tickets, done, line) => {
    await openAt(plan({ tickets, done }));
    expect(await screen.findByText(line)).toBeVisible();
    expect(
      screen.getByText(
        "Its commands come from the repository. Nothing runs before you confirm them.",
      ),
    ).toBeVisible();
    expect(
      screen.getByText(
        "Nothing is pushed. Tickets merge into main on this computer.",
      ),
    ).toBeVisible();
  });

  it("opens with uncommitted changes, which it lists", async () => {
    await openAt(plan({ dirty: [" M app.py"] }));
    expect(
      await screen.findByText(
        "1 uncommitted change on main. Opening changes nothing in them.",
      ),
    ).toBeVisible();
    expect(screen.getByText("M app.py")).toBeVisible();
    expect(button("Open project")).toBeEnabled();
  });

  it("offers the origin and fills it in with one click only", async () => {
    await openAt(plan({ origin: ORIGIN }));
    await nameField();
    const remote = screen.getByLabelText(/GitHub remote/);
    expect(remote).toHaveValue("");
    await press("Push to origin");
    expect(remote).toHaveValue(ORIGIN);
    expect(
      screen.getByText(
        "Tickets are pushed to main on me/demo, as the plan's merge rules say.",
      ),
    ).toBeVisible();
    await press("Open project");
    expect(await sent()).toMatchObject({ git_remote: ORIGIN });
  });

  it("offers no button for an origin that the repository blocks", async () => {
    await openAt(plan({ origin: ORIGIN, origin_push_blocked: true }));
    expect(
      await screen.findByText(/This repo blocks pushing to its origin/),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Push to origin" })).toBeNull();
  });

  it("shows a problem in full as plain text until it is gone", async () => {
    const problem = "commands.test: <b>bad</b>\n[x](http://evil) `y`";
    await openAt(plan({ problem }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(problem);
    expect(alert.querySelector("b, a, code")).toBeNull();
    expect(button("Open project")).toBeDisabled();
    expect(button("Open project")).toHaveAccessibleDescription(
      "This plan can't be opened yet",
    );
    await userEvent.type(await nameField(), "-mine");
    folders[HERE] = plan();
    await press("Check again");
    await waitFor(() => {
      expect(button("Open project")).toBeEnabled();
    });
    expect(await nameField()).toHaveValue("demo-mine");
    expect(await nameField()).toHaveFocus();
  });

  it("Check again follows a folder that has no plan any more", async () => {
    await openAt(plan({ problem: "broken" }));
    await screen.findByText("broken");
    folders[HERE] = folder("no_git");
    await press("Check again");
    await waitFor(() => {
      expect(field()).toHaveValue(HERE);
    });
  });
});

describe("while it works, and after", () => {
  const REASON = "It can't be undone any more. This finishes in a moment.";
  const run = async (at: Folder, reply: Job | Error) => {
    jobReply = reply;
    await openAt(at);
    await nameField();
    if (at.kind === "new") {
      await screen.findByText("fastapi-react");
    }
    await press(at.kind === "plan" ? "Open project" : "Create project");
  };

  it("opens a created project on its spec", async () => {
    await run(CODE, job("existing", "succeeded", [step("plan", "passed")]));
    expect(await screen.findByText("Panel at /p/demo?tab=spec")).toBeVisible();
    expect(screen.getByText(CREATED_TOAST)).toBeVisible();
  });

  it("opens one with a plan on its tickets", async () => {
    await run(plan(), job("plan", "succeeded", [step("open", "passed")]));
    expect(
      await screen.findByText("Panel at /p/demo?tab=tickets"),
    ).toBeVisible();
    expect(screen.getByText(OPENED_TOAST)).toBeVisible();
  });

  it("stays when the plan couldn't go into the repository, and says why", async () => {
    const message = "main is ahead of <i>origin</i>\nPush it first";
    await run(
      CODE,
      job(
        "existing",
        "succeeded",
        [step("workspace", "passed"), step("plan", "skipped", { message })],
        { can_cancel: false },
      ),
    );
    const said = await screen.findByRole("alert");
    expect(said.textContent).toBe(
      `The project is ready. Its plan stays on this machine:${message}You can move it later in Settings`,
    );
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    await waitFor(() => {
      expect(button("Open project")).toHaveFocus();
    });
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText("Panel at /p/demo?tab=spec")).toBeVisible();
  });

  it("can't be cancelled or closed once it can't be undone", async () => {
    await run(
      CODE,
      job("existing", "running", [step("plan", "running")], {
        can_cancel: false,
      }),
    );
    await waitFor(() => {
      expect(button("Cancel")).toBeDisabled();
    });
    expect(button("Cancel")).toHaveAccessibleDescription(REASON);
    expect(button("Close")).toBeDisabled();
    expect(button("Close")).toHaveAccessibleDescription(REASON);
    escape();
    expect(dialog()).not.toBeNull();
  });

  it("only skips the check once the project is complete", async () => {
    const message = "The test command failed";
    await run(
      CODE,
      job(
        "existing",
        "running",
        [
          step("commands", "running", {
            passed: ["install"],
            failed: ["lint"],
          }),
        ],
        { complete: true },
      ),
    );
    const skip = await screen.findByRole("button", { name: "Skip the check" });
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    expect(
      screen.getByText("If a command fails, the project opens all the same."),
    ).toBeVisible();
    jobReply = job(
      "existing",
      "succeeded",
      [step("commands", "skipped", { failed: ["test"], message })],
      { complete: true },
    );
    await userEvent.click(skip);
    expect(POST).toHaveBeenCalledWith("/api/jobs/{job_id}/cancel", {
      params: { path: { job_id: "j1" } },
    });
    expect(await screen.findByText("Panel at /p/demo?tab=spec")).toBeVisible();
  });

  it("can be closed while the commands are checked, without a question", async () => {
    await run(
      CODE,
      job("existing", "running", [step("commands", "running")], {
        complete: true,
      }),
    );
    await screen.findByRole("button", { name: "Skip the check" });
    await press("Close");
    expect(dialog()).toBeNull();
    expect(POST).not.toHaveBeenCalledWith(
      "/api/jobs/{job_id}/cancel",
      expect.anything(),
    );
  });

  it.each<[Folder, Step["name"], string | null, string]>([
    [CODE, "workspace", "name", "Project name"],
    [CODE, "repo", "repo_path", "Repo folder"],
    [CODE, "commands", "commands.lint", "lint"],
    [folder("new"), "repo", "template", "fastapi-react"],
    [folder("new"), "commit", "git_remote", "GitHub remote (optional)"],
    [folder("new"), "commit", null, "Project name"],
    [plan(), "open", "repo_path", "Repo folder"],
    [plan(), "open", null, "Project name"],
  ])("$kind: Fix after %s failed", async (at, name, about, label) => {
    const source =
      at.kind === "plan"
        ? "plan"
        : at.kind === "code"
          ? "existing"
          : "template";
    await run(
      at,
      job(source, "failed", [
        step(name, "failed", { field: about, message: "It failed" }),
      ]),
    );
    expect(await screen.findByText("It failed")).toBeVisible();
    expect(button("Fix")).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(
      screen.getByLabelText(new RegExp(`^${label.replace(/[()]/g, "\\$&")}`)),
    ).toHaveFocus();
    expect(screen.queryByText("It failed")).toBeNull();
  });

  it("says so when the daemon stops answering, and can be closed", async () => {
    await run(
      CODE,
      job("existing", "running", [step("plan", "running")], {
        can_cancel: false,
      }),
    );
    await waitFor(() => {
      expect(button("Close")).toBeDisabled();
    });
    jobReply = new Error("connection refused");
    expect(
      await screen.findByText("Can't see how far it is: connection refused"),
    ).toBeVisible();
    await press("Close");
    expect(dialog()).toBeNull();
  });

  it("goes on when only the first answer was lost", async () => {
    await run(plan(), new Error("connection refused"));
    await screen.findByText(/Can't see how far it is/);
    jobReply = job("plan", "succeeded", [step("open", "passed")]);
    expect(
      await screen.findByText("Panel at /p/demo?tab=tickets"),
    ).toBeVisible();
  });

  it("shows a daemon that is gone when the form is sent", async () => {
    await openAt(CODE);
    await nameField();
    POST.mockRejectedValue(new Error("The daemon isn't running"));
    await press("Create project");
    expect(await screen.findByText("The daemon isn't running")).toBeVisible();
    expect(button("Create project")).toBeEnabled();
  });
});

describe("the keyboard", () => {
  it("goes the whole way without a mouse", async () => {
    folders["/code/demo/src"] = folder("inside", { root: HERE });
    folders[HERE] = plan({ origin: ORIGIN });
    jobReply = job("plan", "running", [step("open", "running")]);
    await open();
    // showModal() focuses the first control; its stand-in for jsdom doesn't.
    act(() => {
      field().focus();
    });
    await userEvent.keyboard("/code/demo/src{Enter}");
    await screen.findByText(/is part of the repository/);
    expect(field()).toHaveFocus();
    await userEvent.tab(); // Browse…
    await userEvent.tab();
    expect(button(`Open ${HERE}`)).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(await nameField()).toHaveFocus();
    await userEvent.tab(); // the folder
    await userEvent.tab(); // the remote
    await userEvent.tab();
    expect(button("Push to origin")).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByLabelText(/GitHub remote/)).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    const steps = await screen.findByRole("region", {
      name: "Opening the project",
    });
    expect(steps.parentElement).toHaveFocus();
    jobReply = job("plan", "succeeded", [step("open", "passed")]);
    expect(
      await screen.findByText("Panel at /p/demo?tab=tickets"),
    ).toBeVisible();
  });

  it("Escape closes both steps, asks while a job runs, and then starts anew", async () => {
    folders[HERE] = CODE;
    await open();
    escape();
    expect(dialog()).toBeNull();
    await press("Open project");
    await browse(HERE);
    await nameField();
    escape();
    expect(dialog()).toBeNull();
    await press("Open project");
    expect(field()).toHaveValue("");
    await browse(HERE);
    await nameField();
    await press("Create project");
    await screen.findByRole("region", { name: "Creating the project" });
    escape();
    expect(dialog()).not.toBeNull(); // Cancel asks first
    await press("Cancel");
    escape("Stop and remove what was created?");
    expect(dialog()).not.toBeNull();
  });
});

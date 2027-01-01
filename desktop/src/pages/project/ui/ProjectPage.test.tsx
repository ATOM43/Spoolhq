import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ProjectDetail } from "@/entities/project";
import type { Schemas } from "@/shared/api";
import {
  api,
  DaemonError,
  getDaemonInfo,
  getHealth,
  getVersion,
  subscribeEvents,
} from "@/shared/api";

import { SET_UP_FIRST } from "@/features/settings";

import { ProjectPage } from "./ProjectPage";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return {
    ...actual,
    api: { GET: vi.fn(), POST: vi.fn(), PUT: vi.fn() },
    subscribeEvents: vi.fn(),
    getDaemonInfo: vi.fn(),
    getHealth: vi.fn(),
    getVersion: vi.fn(),
  };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;

const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });

const PROBLEM = {
  file: "/w/demo/project.yaml",
  field: "merge_policy.max_diff_lines",
  message: "must be greater than 0",
};

type Job = Schemas["JobView"];

let detail: ProjectDetail;
let job: Job;

const JOB_ID = "a".repeat(32);

function creationJob(
  state: Job["state"],
  commands: Job["steps"][number]["state"] = "running",
): Job {
  const step = (
    name: Job["steps"][number]["name"],
    title: string,
    stepState: Job["steps"][number]["state"],
  ) => ({
    name,
    title,
    state: stepState,
    duration_s: null,
    passed: [],
    failed: [],
    message: stepState === "failed" ? "The test command failed" : null,
    output: stepState === "failed" ? "FAILED test_example" : null,
    field: stepState === "failed" ? "commands.test" : null,
  });
  return {
    id: JOB_ID,
    project: "demo",
    source: "empty",
    can_cancel: true,
    complete: false,
    state,
    steps: [
      step("workspace", "Create workspace", "passed"),
      step("repo", "Prepare repo", "passed"),
      step("commands", "Check commands", commands),
      step("commit", "Initial commit", "pending"),
    ],
    rollback:
      state === "running" ? null : { removed: ["/code/demo"], left: [] },
  };
}

const CREATING = {
  run_state: "creating",
  job_id: JOB_ID,
  repo: null,
  default_branch: null,
  has_spec: false,
  unattended: false,
};

function project(extra: Partial<ProjectDetail> = {}): ProjectDetail {
  return {
    name: "demo",
    done: 0,
    total: 0,
    run_state: "idle",
    needs_you: 0,
    latest_seq: 0,
    draft: 0,
    remaining_h: 0,
    has_spec: true,
    unattended: false,
    repo: "/code/demo",
    default_branch: "main",
    remote: null,
    invalid_tickets: 0,
    plan: { place: "machine", open_move: null, gone: false },
    ready: 0,
    unblock_queued: 0,
    needs_model: false,
    first_plan: true,
    next_ticket: null,
    idle: null,
    ...extra,
  };
}

function showPanel(path = "/p/demo") {
  const router = createMemoryRouter(
    [
      { path: "/", element: <p>The Home page</p> },
      { path: "/p/:id", element: <ProjectPage /> },
    ],
    { initialEntries: [path] },
  );
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

const LOGGED_IN = {
  name: "claude-code-cli",
  installed: true,
  logged_in: true,
  reason: null,
};
const LIVE = {
  project: "demo",
  active: true,
  working: true,
  run: {
    id: 1,
    kind: "ticket",
    ticket_id: "T01",
    status: "running",
    reason: null,
    started_at: "2026-11-05T10:00:00Z",
    ended_at: null,
    reset_at: null,
    progress_note: null,
  },
  attempts: 1,
  input_tokens: 0,
  output_tokens: 0,
  phases: [],
};
let backends: (typeof LOGGED_IN)[] = [];

const projectCalls = () =>
  GET.mock.calls.filter(([path]) => path === "/api/projects/{name}").length;

describe("project panel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(getDaemonInfo).mockResolvedValue({
      port: 8765,
      tokenPresent: true,
      tokenPath: "/t",
      launch: { state: "external" },
    });
    vi.mocked(getHealth).mockResolvedValue({ status: "ok" });
    vi.mocked(getVersion).mockResolvedValue({ version: "0.0.0" });
    vi.mocked(subscribeEvents).mockReturnValue(() => undefined);
    detail = project();
    backends = [LOGGED_IN];
    GET.mockImplementation((path) => {
      if (path === "/api/projects/{name}") {
        return ok(detail);
      }
      if (path === "/api/jobs/{job_id}") {
        return ok(job);
      }
      if (path === "/api/agents") {
        return ok({
          backends,
          graphify: { state: "unavailable", version: null, size: null },
        });
      }
      if (path === "/api/settings") {
        return ok({ secrets: { anthropic: { set: false, source: null } } });
      }
      if (path === "/api/projects/{name}/settings") {
        return Promise.resolve({
          data: { settings: { name: "demo" } },
          response: new Response(null, { headers: { ETag: '"e1"' } }),
        });
      }
      if (path === "/api/projects/{name}/spec") {
        return ok({ content: "# Objective" });
      }
      if (path === "/api/projects/{name}/plan/move") {
        return ok({
          files: [],
          question: "SpoolHQ copies the last one.",
          problem: null,
        });
      }
      if (path === "/api/projects/{name}/runs/current") {
        return detail.settings_error
          ? Promise.reject(
              new DaemonError({
                kind: "api",
                status: 422,
                code: "validation_error",
                message: "project.yaml: invalid",
                field: null,
                etag: null,
                current: null,
              }),
            )
          : ok({
              project: "demo",
              active: false,
              working: false,
              run: null,
              attempts: 0,
              input_tokens: 0,
              output_tokens: 0,
              phases: [],
            });
      }
      if (path === "/api/projects/{name}/tracker") {
        return ok({
          kind: null,
          state: "off",
          pending: 0,
          last_error: null,
          last_synced_at: null,
          failed_at: null,
        });
      }
      throw new Error(`unexpected GET ${path}`);
    });
  });

  it("shows the breadcrumb, repo, branch, remote and guidance", async () => {
    showPanel();
    expect(
      await screen.findByRole("heading", { name: "demo" }),
    ).toBeInTheDocument();
    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(crumbs).getByRole("link", { name: "Home" })).toHaveAttribute(
      "href",
      "/",
    );
    expect(screen.getByText("/code/demo")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Copy repository path" }),
    ).toBeInTheDocument();
    expect(screen.getByText("main")).toBeInTheDocument();
    // The header's tracker line asks for the sync state (answered, not thrown).
    expect(GET).toHaveBeenCalledWith(
      "/api/projects/{name}/tracker",
      expect.anything(),
    );
    expect(screen.getByText("Local git · no remote")).toBeInTheDocument();
    expect(
      screen.getByText("No plan yet · write the spec, then generate a plan"),
    ).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Tickets 0" })).toBeInTheDocument();
  });

  it("takes the spec reason from has_spec, so the starter text is no spec", async () => {
    detail = project({ has_spec: false }); // the spec GET answers non-blank text
    showPanel();
    const run = await screen.findByRole("button", { name: /^Run next/ });
    expect(run).toHaveAccessibleDescription("Write a spec first");
  });

  it("with a real spec and no tickets: Generate a plan first", async () => {
    showPanel();
    const run = await screen.findByRole("button", { name: /^Run next/ });
    expect(run).toHaveAccessibleDescription("Generate a plan first");
  });

  it("shows Creating… and the live checklist while the project is created, then Spec", async () => {
    detail = project(CREATING);
    job = creationJob("running");
    showPanel();
    const checklist = await screen.findByRole("region", {
      name: "Creating the project",
    });
    expect(screen.getByText("Creating…")).toBeInTheDocument();
    expect(
      checklist.querySelector('[data-step="commands"][data-state="running"]'),
    ).not.toBeNull();
    expect(screen.queryByRole("tab")).toBeNull();
    expect(subscribeEvents).not.toHaveBeenCalled();
    const read = GET.mock.calls.map(([path]) => path);
    expect(read).not.toContain("/api/projects/{name}/spec");
    expect(read).not.toContain("/api/projects/{name}/runs/current");

    detail = project({ has_spec: false });
    job = creationJob("succeeded", "passed");
    const spec = await screen.findByRole(
      "tab",
      { name: "Spec" },
      { timeout: 3000 },
    );
    expect(spec).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText("Creating…")).toBeNull();
  });

  it("says the project wasn't created when its creation fails", async () => {
    detail = project(CREATING);
    job = creationJob("failed", "failed");
    showPanel();
    expect(
      await screen.findByText("This project wasn't created"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Home" })).toHaveAttribute(
      "href",
      "/",
    );
    expect(screen.getByText("FAILED test_example")).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it("an open tab goes Home when its project is deleted", async () => {
    showPanel();
    await screen.findByRole("tab", { name: "Run" });
    const answer = GET.getMockImplementation();
    GET.mockImplementation((path, init) =>
      path === "/api/projects/{name}"
        ? Promise.reject(
            new DaemonError({
              kind: "api",
              status: 404,
              code: "not_found",
              message: "no project 'demo'",
              field: null,
              etag: null,
              current: null,
            }),
          )
        : answer?.(path, init),
    );
    // What the daemon's 4404 does to the open stream.
    act(() => {
      vi.mocked(subscribeEvents).mock.calls[0]?.[0].onStop?.("no such project");
    });
    expect(await screen.findByText("The Home page")).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it.each([
    ["running", "Cancel the run first"],
    ["idle", null],
  ] as const)("a %s project's delete button", async (status, reason) => {
    const answer = GET.getMockImplementation();
    GET.mockImplementation((path, init) =>
      path === "/api/projects/{name}/runs/current" && status === "running"
        ? ok(LIVE)
        : answer?.(path, init),
    );
    showPanel("/p/demo?tab=settings");
    const name = "Delete project…";
    await screen.findByRole("button", { name });
    await waitFor(() => {
      const button = screen.getByRole("button", { name }); // replaced once the run is known
      if (reason) {
        expect(button).toBeDisabled();
        expect(button).toHaveAccessibleDescription(reason);
      } else {
        expect(button).toBeEnabled();
      }
    });
  });

  it("opens on the tab the link asks for", async () => {
    showPanel("/p/demo?tab=run");
    expect(
      await screen.findByRole("tab", { name: "Run", selected: true }),
    ).toBeInTheDocument();
  });

  it("opens the Settings tab from ?tab=settings and asks before leaving with changes", async () => {
    showPanel("/p/demo?tab=settings");
    expect(
      await screen.findByRole("tab", { name: "Settings", selected: true }),
    ).toBeInTheDocument();
    await userEvent.type(
      await screen.findByLabelText("Reviewer model"),
      "gpt-5",
    );
    await userEvent.click(screen.getByRole("tab", { name: "Spec" }));
    const confirm = screen.getByRole("dialog", {
      name: "Leave without saving?",
    });
    await userEvent.click(
      within(confirm).getByRole("button", { name: "Keep going" }),
    );
    expect(
      screen.getByRole("tab", { name: "Settings", selected: true }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Spec" }));
    await userEvent.click(
      screen.getByRole("button", { name: "Discard changes" }),
    );
    expect(
      screen.getByRole("tab", { name: "Spec", selected: true }),
    ).toBeInTheDocument();
  });

  it("leaves the Settings tab at once without changes", async () => {
    showPanel("/p/demo?tab=settings");
    await screen.findByLabelText("Reviewer model");
    await userEvent.click(screen.getByRole("tab", { name: "Run" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      screen.getByRole("tab", { name: "Run", selected: true }),
    ).toBeInTheDocument();
  });

  it("shows the bar for commands that fail in every tab but Settings", async () => {
    const check = {
      gate: "test",
      command: "just test",
      status: "failed",
      commit: "c",
      time: "t",
      output: "1 failed",
    } as const;
    detail = project({ commands_check: [check] });
    showPanel("/p/demo?tab=settings");
    await screen.findByLabelText("Reviewer model");
    const bar = { name: "Commands that fail" };
    expect(screen.queryByRole("region", bar)).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Run" }));
    expect(await screen.findByRole("region", bar)).toBeVisible();
  });

  it("links the invalid-settings bar to the Settings tab", async () => {
    detail = project({ settings_error: PROBLEM });
    showPanel("/p/demo?tab=spec");
    const bar = await screen.findByRole("alert");
    await userEvent.click(
      within(bar).getByRole("button", { name: "Open Settings tab" }),
    );
    expect(
      screen.getByRole("tab", { name: "Settings", selected: true }),
    ).toBeInTheDocument();
  });

  it("shows a red bar naming the invalid field, and Reload refetches", async () => {
    detail = project({
      repo: null,
      default_branch: null,
      settings_error: PROBLEM,
    });
    showPanel();
    const bar = await screen.findByRole("alert");
    expect(bar).toHaveTextContent(
      "project.yaml: merge_policy.max_diff_lines: must be greater than 0",
    );
    expect(bar).toHaveTextContent("/w/demo/project.yaml");
    expect(
      within(bar).getByRole("button", { name: "Copy settings file path" }),
    ).toBeInTheDocument();
    expect(within(bar).queryByRole("button", { name: /^Keep a/ })).toBeNull();
    expect(screen.getByRole("button", { name: /^Run next/ })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: /^Run next/ }),
    ).toHaveAccessibleDescription("Fix project.yaml first");

    detail = project();
    const before = projectCalls();
    await userEvent.click(within(bar).getByRole("button", { name: "Reload" }));
    await waitFor(() => {
      expect(projectCalls()).toBe(before + 1);
    });
    await waitFor(() => {
      expect(screen.queryByText(/merge_policy/)).toBeNull();
    });
  });

  it("starts and moves nothing while a move was cut short", async () => {
    detail = project({
      total: 3,
      next_ticket: "T01",
      ready: 1,
      plan: { place: "machine", open_move: "repository", gone: false },
    });
    showPanel("/p/demo?tab=settings");
    expect(
      await screen.findByRole("button", { name: "Move again" }),
    ).toBeEnabled();
    const names = [/^Run next/, "Run all", "Move into the repository…"];
    for (const name of names) {
      const button = await screen.findByRole("button", { name });
      expect(button).toBeDisabled();
      expect(button).toHaveAccessibleDescription(
        "Finish moving the plan first",
      );
    }
  });

  it("says in every tab why the plan stayed on this machine", async () => {
    detail = project({
      plan: {
        place: "machine",
        open_move: null,
        gone: false,
        stayed: "the repository had uncommitted changes.",
      },
    });
    const user = userEvent.setup();
    showPanel("/p/demo?tab=tickets");
    const text = /only on this machine: the repository had uncommitted/;
    expect(await screen.findByText(text)).toBeVisible();
    await user.click(screen.getByRole("tab", { name: "Settings" }));
    expect(screen.getByText(text)).toBeVisible();
  });

  it("offers a copy of a plan that is gone, also in Settings", async () => {
    vi.mocked(api.POST).mockImplementation(() => {
      detail = project();
      return ok(undefined) as never;
    });
    detail = project({
      repo: null,
      default_branch: null,
      settings_error: {
        file: "/w/demo/project.yaml",
        field: null,
        message: "The plan is no longer in the repository. Run: spool project",
      },
      plan: { place: "repository", open_move: null, gone: true },
    });
    const answer = GET.getMockImplementation();
    GET.mockImplementation((path, ...rest) =>
      path === "/api/projects/{name}/settings" && detail.settings_error
        ? Promise.reject(new Error("The plan is no longer there. Run: spool"))
        : answer?.(path, ...rest),
    );
    showPanel("/p/demo?tab=settings");
    const gone =
      "The plan is no longer in the repository. Someone moved it out.";
    // The red bar and the Settings tab say the same, and so does the header.
    await waitFor(() => {
      expect(screen.getAllByRole("alert")).toHaveLength(2);
    });
    for (const alert of screen.getAllByRole("alert")) {
      expect(alert).toHaveTextContent(gone);
    }
    expect(screen.queryByText(/fix project\.yaml|Run: spool/i)).toBeNull();
    expect(
      screen.getByRole("button", { name: "Run next" }),
    ).toHaveAccessibleDescription(gone);
    const [bar] = screen.getAllByRole("alert");
    if (!bar) {
      throw new Error("no red bar");
    }
    expect(bar).not.toHaveTextContent("spool project");
    expect(
      screen.getByRole("region", { name: "Where the plan is" }),
    ).toBeInTheDocument();
    const keep = "Keep a copy on this machine…";
    await userEvent.click(within(bar).getByRole("button", { name: keep }));
    const dialog = screen.getByRole("dialog", {
      name: "Move to this machine?",
    });
    await within(dialog).findByText("SpoolHQ copies the last one.");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Cancel" }),
    );
    expect(screen.getByRole("button", { name: keep })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: keep }));
    const go = { name: "Move to this machine" };
    await waitFor(() => {
      expect(screen.getByRole("button", go)).toBeEnabled();
    });
    await userEvent.click(screen.getByRole("button", go));
    await waitFor(() => {
      expect(screen.queryByText(/Someone moved it out/)).toBeNull();
    });
    expect(api.POST).toHaveBeenCalledExactlyOnceWith(
      "/api/projects/{name}/plan/move",
      { params: { path: { name: "demo" } }, body: { to: "machine" } },
    );
  });

  it("opens Settings from the gear, also with an invalid project.yaml", async () => {
    detail = project({ settings_error: PROBLEM });
    showPanel();
    await screen.findByRole("alert");
    const gear = screen.getByRole("button", { name: "App settings" });
    expect(gear).toBeEnabled();
    await userEvent.click(gear);
    const dialog = screen.getByRole("dialog", { name: "Settings" });
    expect(
      within(dialog).getByRole("tab", { name: "Agents", selected: true }),
    ).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("links a 'set up an agent' reason to Settings on the Agents tab", async () => {
    backends = [{ ...LOGGED_IN, logged_in: false }];
    detail = project({ total: 3, next_ticket: "T01" });
    showPanel();
    // Re-rendered disabled once the agents answer, so look it up each time.
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /^Run next/ }),
      ).toHaveAccessibleDescription(SET_UP_FIRST);
    });
    await userEvent.click(
      screen.getAllByRole("button", {
        name: "Open Settings",
      })[0] as HTMLElement,
    );
    const dialog = screen.getByRole("dialog", { name: "Settings" });
    expect(
      within(dialog).getByRole("tab", { name: "Agents", selected: true }),
    ).toBeInTheDocument();
  });
});

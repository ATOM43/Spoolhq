import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Plan } from "@/entities/plan";
import { CONFIRM_FIRST, type ProjectDetail } from "@/entities/project";
import { SET_UP_FIRST } from "@/features/settings";
import {
  api,
  getDaemonInfo,
  getHealth,
  getVersion,
  subscribeEvents,
} from "@/shared/api";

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
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
const ok = (data: unknown) =>
  Promise.resolve({
    data,
    response: new Response(null, { headers: { ETag: '"e1"' } }),
  });

const CONFIRMED = { state: "confirmed", offered: false, described: false };
const DESCRIBED = { ...CONFIRMED, described: true };
const NO_PLAN = {
  state: "none",
  generated_at: null,
  feature: null,
  ticket_count: 0,
  total_h: 0,
  problems: [],
  warnings: [],
  missing_inputs: [],
  not_built: [],
  understood: [],
  stack: null,
  ui_commit: null,
  run: null,
} as unknown as Plan;
const PLANNING: Partial<Plan> = {
  state: "planning",
  run: {
    id: 3,
    attempt: 1,
    status: "running",
    reason: null,
    feature: null,
    started_at: "2026-12-31T10:00:00Z",
    ended_at: null,
  },
};

let detail: ProjectDetail;
let plan: Plan;
let loggedIn: boolean;
let live: boolean;
let tickets: unknown[];

const project = (extra: object): ProjectDetail =>
  ({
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
    first_plan: false,
    next_ticket: null,
    idle: null,
    context: CONFIRMED,
    ...extra,
  }) as ProjectDetail;

const ticket = (id: string, status: string) => ({
  id,
  unblock_queued: false,
  file_name: `${id}-x.md`,
  meta: { id, title: `Title ${id}`, phase: 0, status, estimate_h: 1 },
  body: "",
  done_when: [],
  activity: null,
});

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
  plan = NO_PLAN;
  detail = project({});
  loggedIn = true;
  live = false;
  tickets = [];
  POST.mockImplementation(() => ok({ run_id: 1 }));
  GET.mockImplementation((path) => {
    switch (path) {
      case "/api/projects/{name}":
        return ok(detail);
      case "/api/agents":
        return ok({
          backends: [{ installed: true, logged_in: loggedIn }],
          graphify: { state: "unavailable", version: null, size: null },
        });
      case "/api/settings":
        return ok({ secrets: { anthropic: { set: false, source: null } } });
      case "/api/projects/{name}/settings":
        return ok({ settings: { name: "demo" } });
      case "/api/projects/{name}/spec":
        return ok({ content: "# Objective" });
      case "/api/projects/{name}/context":
        return ok({
          state: "confirmed",
          offered: false,
          unconfirmed: [],
          shortened: [],
          left_out: [],
          job: null,
        });
      case "/api/projects/{name}/plan":
        return ok(plan);
      case "/api/projects/{name}/tickets":
        return ok({ tickets, invalid: [] });
      case "/api/projects/{name}/features":
        return ok({ features: [], invalid: [] });
      case "/api/projects/{name}/follow-ups":
        return ok({ items: [] });
      case "/api/projects/{name}/ui-references":
        return ok({
          enabled: true,
          folder: "docs/ui",
          images: [],
          skipped: [],
        });
      case "/api/projects/{name}/runs/{run_id}/events":
        return ok({ items: [], next_after: null, total: 0 });
      case "/api/projects/{name}/runs/current":
        return ok({
          project: "demo",
          active: live,
          working: live,
          run: live
            ? { id: 9, kind: "ticket", ticket_id: "T01", status: "running" }
            : null,
          attempts: 0,
          input_tokens: 0,
          output_tokens: 0,
          phases: [],
        });
      case "/api/projects/{name}/tracker":
        return ok({ kind: null, state: "off", pending: 0 });
    }
    throw new Error(`unexpected GET ${path}`);
  });
});

const show = (tab: "spec" | "tickets") => {
  const router = createMemoryRouter(
    [{ path: "/p/:id", element: <ProjectPage /> }],
    { initialEntries: [`/p/demo?tab=${tab}`] },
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
};
const tabPanel = async (tab: "Spec" | "Tickets") =>
  within(await screen.findByRole("tabpanel", { name: new RegExp(`^${tab}`) }));

describe("which button starts work", () => {
  // The daemon decides `first_plan` (tests/services/planner/test_features.py); these are the
  // projects it knows, with what it answers.
  it.each([
    ["an empty project", { first_plan: true }, "Generate plan"],
    [
      "a template without a plan",
      { first_plan: true, template: "fastapi-react" },
      "Generate plan",
    ],
    ["an approved ticket", { total: 1, ready: 1 }, "New work"],
    ["code, described", { context: DESCRIBED }, "New work"],
    ["code, not described", {}, "New work"],
    [
      "a clone of a shared project",
      { total: 2, plan: { place: "repository", open_move: null, gone: false } },
      "New work",
    ],
  ])("%s", async (_name, extra, expected) => {
    detail = project(extra);
    tickets = detail.total ? [ticket("T01", "ready")] : [];
    show("tickets");
    const other = expected === "New work" ? "Generate plan" : "New work";
    const list = await tabPanel("Tickets");
    expect(await list.findByRole("button", { name: expected })).toBeEnabled();
    expect(list.queryByRole("button", { name: other })).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Spec" }));
    const spec = await tabPanel("Spec");
    expect(await spec.findByRole("button", { name: expected })).toBeEnabled();
    expect(spec.queryByRole("button", { name: other })).toBeNull();
    expect(screen.queryByRole("button", { name: "Re-plan" })).toBeNull();
  });

  it("a draft plan of the whole product keeps Generate plan, off, and Re-plan", async () => {
    detail = project({ first_plan: true, total: 1, draft: 1 });
    tickets = [ticket("T01", "draft")];
    plan = { ...NO_PLAN, state: "draft", ticket_count: 1 };
    show("tickets");
    const list = await tabPanel("Tickets");
    expect(await list.findByRole("button", { name: "Re-plan" })).toBeEnabled();
    expect(list.queryByRole("button", { name: "New work" })).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Spec" }));
    const spec = await tabPanel("Spec");
    expect(
      await spec.findByRole("button", { name: "Generate plan" }),
    ).toHaveAccessibleDescription(/A draft plan exists/);
  });
});

const openDialog = async () => {
  show("tickets");
  const list = await tabPanel("Tickets");
  await userEvent.click(await list.findByRole("button", { name: "New work" }));
  return within(await screen.findByRole("dialog", { name: "New work" }));
};

describe("New work on the page", () => {
  it.each<[string, string, object, () => void]>([
    [
      SET_UP_FIRST,
      "Open Settings",
      {},
      () => {
        loggedIn = false;
      },
    ],
    [
      "The planner can't run: not logged in",
      "Open agent settings",
      { agents_problem: "the planner can't run: not logged in" },
      () => undefined,
    ],
    [
      "Planner is running",
      "Show the tickets",
      {},
      () => {
        plan = { ...NO_PLAN, ...PLANNING };
      },
    ],
    [
      "Approve or discard the drafts of F02 first",
      "Show the tickets",
      { total: 2, draft: 1 },
      () => {
        plan = { ...NO_PLAN, state: "draft", feature: "F02" };
        tickets = [ticket("T01", "done")];
      },
    ],
    [
      "Approve or discard the drafts of the plan first",
      "Show the tickets",
      { total: 2, draft: 1 },
      () => {
        plan = { ...NO_PLAN, state: "draft" };
        tickets = [ticket("T01", "done")];
      },
    ],
    [
      "Describe the project first: one sentence in CONTEXT.md is enough",
      "Open Spec",
      { context: { ...CONFIRMED, state: "missing" } },
      () => undefined,
    ],
    [
      "Confirm CONTEXT.md first",
      "Open Spec",
      { context: { ...CONFIRMED, state: "unconfirmed" } },
      () => undefined,
    ],
    [
      "SpoolHQ can't set up tests: it uses Poetry. Set the test command in Settings",
      "Open the project's settings",
      {
        setup_refusal:
          "SpoolHQ can't set up tests: it uses Poetry. Set the test command in Settings",
      },
      () => undefined,
    ],
    [
      CONFIRM_FIRST,
      "Show it",
      { confirmation: { hash: "h", changes: [], values: [], commands: {} } },
      () => undefined,
    ],
    [
      "Finish moving the plan first",
      "Show it",
      { plan: { place: "machine", open_move: "repository", gone: false } },
      () => undefined,
    ],
    [
      "Fix project.yaml first",
      "Show it",
      {
        settings_error: {
          file: "project.yaml",
          field: null,
          message: "invalid",
        },
      },
      () => undefined,
    ],
  ])("says: %s", async (reason, link, extra, arrange) => {
    detail = project(extra);
    arrange();
    const dialog = await openDialog();
    await waitFor(() => {
      expect(
        dialog.getByRole("button", { name: "Plan feature" }),
      ).toHaveAccessibleDescription(
        // What the form itself lacks comes first.
        "Give it a title first",
      );
      expect(dialog.getByText(/can't be planned now/)).toHaveTextContent(
        reason,
      );
    });
    await userEvent.type(
      dialog.getByRole("textbox", { name: "Title" }),
      "Reminders",
    );
    await userEvent.type(
      dialog.getByRole("textbox", { name: "What it should do" }),
      "Remind.",
    );
    expect(
      dialog.getByRole("button", { name: "Plan feature" }),
    ).toHaveAccessibleDescription(reason);
    expect(dialog.getByRole("button", { name: link })).toBeEnabled();
    expect(
      dialog.getByRole("button", { name: "Save for later" }),
    ).toBeEnabled();
  });

  it("opens while a ticket runs", async () => {
    live = true;
    detail = project({ total: 1, run_state: "running" });
    tickets = [ticket("T01", "running")];
    const dialog = await openDialog();
    expect(dialog.queryByText(/can't be planned now/)).toBeNull();
  });

  it.each(["missing", "unconfirmed"])(
    "a bug can be planned with CONTEXT.md %s",
    async (state) => {
      detail = project({ context: { ...CONFIRMED, state } });
      const dialog = await openDialog();
      expect(await dialog.findByText(/can't be planned now/)).toBeVisible();
      await userEvent.click(dialog.getByRole("radio", { name: "Bug" }));
      expect(dialog.queryByText(/can't be planned now/)).toBeNull();
    },
  );

  it("a link closes the dialog and goes there", async () => {
    detail = project({ context: { ...CONFIRMED, state: "missing" } });
    const dialog = await openDialog();
    await userEvent.click(dialog.getByRole("button", { name: "Open Spec" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("tab", { name: "Spec" })).toHaveAttribute(
      "data-state",
      "active",
    );
  });

  it.each([
    ["code that was never described", {}, [], true],
    ["a project described from its code", { context: DESCRIBED }, [], false],
    ["an approved ticket", { total: 1 }, [ticket("T01", "done")], false],
  ])("the plan of everything for %s", async (_name, extra, has, offered) => {
    detail = project(extra);
    tickets = has;
    const dialog = await openDialog();
    const link = dialog.queryByRole("button", {
      name: "Plan everything in CONTEXT.md instead",
    });
    expect(link !== null).toBe(offered);
  });
});

it("shows the UI spec as it was once the feature is discarded", async () => {
  detail = project({ total: 1, draft: 1 });
  tickets = [ticket("T03", "draft")];
  plan = {
    ...NO_PLAN,
    state: "draft",
    ticket_count: 1,
    feature: "F01",
  };
  let text = "The fines of F01";
  const before = GET.getMockImplementation() as Handler;
  GET.mockImplementation((path, init) => {
    switch (path) {
      case "/api/projects/{name}/plan/ui-spec/text":
        return Promise.resolve({
          data: { content: text, read_only: null },
          response: new Response(null, { headers: { ETag: `"${text}"` } }),
        });
      case "/api/projects/{name}/plan/ui-spec":
        return ok({ problems: [] });
      case "/api/projects/{name}/features/{feature_id}":
        return ok({
          id: "F01",
          title: "Fines",
          tickets: ["T03"],
          edited: ["UI.md"],
          errors: [],
          discard_blocked: null,
        });
    }
    return before(path, init);
  });
  POST.mockImplementation(() => {
    text = "What was there";
    return ok({ tickets: ["T03"], edited: ["UI.md"] });
  });
  show("spec");
  await userEvent.click(await screen.findByRole("button", { name: "UI" }));
  expect(await screen.findByDisplayValue("The fines of F01")).toBeVisible();

  await userEvent.click(screen.getByRole("tab", { name: /^Tickets/ }));
  const list = await tabPanel("Tickets");
  await userEvent.click(await list.findByRole("button", { name: "Discard" }));
  const dialog = within(
    await screen.findByRole("dialog", { name: "Discard F01?" }),
  );
  expect(
    await dialog.findByRole("list", { name: "Edited drafts" }),
  ).toHaveTextContent("UI.mdThe UI spec");
  await waitFor(() => {
    expect(dialog.getByRole("button", { name: "Discard F01" })).toBeEnabled();
  });
  await userEvent.click(dialog.getByRole("button", { name: "Discard F01" }));
  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  await userEvent.click(screen.getByRole("tab", { name: "Spec" }));
  expect(await screen.findByDisplayValue("What was there")).toBeVisible();
});

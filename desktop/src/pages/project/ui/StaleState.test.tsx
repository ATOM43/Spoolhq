/**
 * T85: a flag set when an action starts clears on every outcome. The panel is the real
 * one (header, Tickets tab, Run tab, event bridge); the daemon's answers are mocked and
 * its events are the envelopes it publishes (`run.status` with `from`, `to`, `reason`).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Plan } from "@/entities/plan";
import type { ProjectDetail } from "@/entities/project";
import type { CurrentRun } from "@/entities/run";
import {
  api,
  DaemonError,
  getDaemonInfo,
  getHealth,
  getVersion,
  subscribeEvents,
  type EventEnvelope,
  type Schemas,
} from "@/shared/api";
import { Toaster } from "@/shared/ui";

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
  Promise.resolve({ data, response: new Response() });

type Run = Schemas["RunDetail"];
type Ticket = Schemas["TicketView"];

function project(extra: Partial<ProjectDetail> = {}): ProjectDetail {
  return {
    name: "demo",
    done: 0,
    total: 2,
    run_state: "idle",
    needs_you: 0,
    latest_seq: 0,
    draft: 0,
    remaining_h: 4,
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
    next_ticket: "T01",
    idle: null,
    ...extra,
  };
}

function ticket(id: string, status: string): Ticket {
  return {
    id,
    unblock_queued: false,
    file_name: `${id}-x.md`,
    meta: {
      id,
      title: `Title ${id}`,
      phase: 0,
      depends_on: [],
      status,
      estimate_h: 2,
      review_required: false,
      unanchored_criteria: false,
      ui_shell: false,
    },
    body: "## Done when\n\n- [ ] works\n",
    done_when: [{ text: "works", checked: false, check: null }],
    activity: null,
  } as Ticket;
}

function runOf(extra: Partial<Run> = {}): Run {
  return {
    id: 7,
    kind: "ticket",
    ticket_id: "T01",
    status: "running",
    reason: null,
    started_at: "2026-12-06T10:00:00Z",
    ended_at: null,
    reset_at: null,
    progress_note: null,
    attempts: [],
    resolutions: [],
    unverified: [],
    ...extra,
  };
}

function currentOf(run: Run | null, active: boolean): CurrentRun {
  return {
    project: "demo",
    active,
    working: active,
    run,
    attempts: run?.attempts.length ?? 0,
    input_tokens: 0,
    output_tokens: 0,
    cost_micro_usd: null,
    phases: [],
    last_merged: null,
    latest_seq: seq,
  };
}

const PLAN: Plan = {
  state: "approved",
  generated_at: null,
  feature: null,
  ticket_count: 2,
  total_h: 4,
  problems: [],
  warnings: [],
  missing_inputs: [],
  not_built: [],
  understood: [],
  stack: null,
  ui_commit: null,
  run: null,
};

let detail: ProjectDetail;
let plan: Plan;
let tickets: Ticket[];
let current: CurrentRun;
let runs: Map<number, Run>;
let listeners: Set<(event: EventEnvelope) => void>;
let seq: number;

/** The envelope the daemon publishes from `RunLog.set_run_status`. */
function runStatus(runId: number, ticketId: string, from: string, to: string) {
  seq += 1;
  return {
    seq,
    run_id: runId,
    attempt: null,
    ticket: ticketId,
    type: "run.status",
    ts: "2026-12-06T10:05:00Z",
    data: { from, to, reason: null },
  } satisfies EventEnvelope;
}

/** The envelope `RunLog.start_plan_run` publishes. */
function planRunStarted(runId: number) {
  seq += 1;
  return {
    seq,
    run_id: runId,
    attempt: null,
    ticket: "plan",
    type: "run.started",
    ts: "2026-12-06T10:01:00Z",
    data: { ticket_id: "plan", kind: "plan" },
  } satisfies EventEnvelope;
}

/** Hands events to every open stream, then lets the bridge's coalescing timer fire. */
async function emit(...events: EventEnvelope[]) {
  await act(async () => {
    for (const event of events) {
      for (const listener of [...listeners]) {
        listener(event);
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 300));
  });
}

function showPanel(path = "/p/demo") {
  const router = createMemoryRouter(
    [{ path: "/p/:id", element: <ProjectPage /> }],
    { initialEntries: [path] },
  );
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider router={router} />
      <Toaster />
    </QueryClientProvider>,
  );
}

const runNext = () => screen.findByRole("button", { name: /^Run next/ });
const runAll = () => screen.findByRole("button", { name: "Run all" });

beforeEach(() => {
  vi.clearAllMocks();
  seq = 10;
  listeners = new Set();
  detail = project();
  plan = PLAN;
  tickets = [ticket("T01", "ready"), ticket("T02", "ready")];
  runs = new Map();
  current = currentOf(null, false);
  vi.mocked(getDaemonInfo).mockResolvedValue({
    port: 8765,
    tokenPresent: true,
    tokenPath: "/t",
    launch: { state: "external" },
  });
  vi.mocked(getHealth).mockResolvedValue({ status: "ok" });
  vi.mocked(getVersion).mockResolvedValue({ version: "0.0.0" });
  vi.mocked(subscribeEvents).mockImplementation((_options, onEvent) => {
    listeners.add(onEvent);
    return () => {
      listeners.delete(onEvent);
    };
  });
  GET.mockImplementation((path, init) => {
    const runId = (init as { params?: { path?: { run_id?: number } } }).params
      ?.path?.run_id;
    switch (path) {
      case "/api/projects/{name}":
        return ok(detail);
      case "/api/projects/{name}/features":
        return ok({ features: [], invalid: [] });
      case "/api/projects/{name}/plan":
        return ok(plan);
      case "/api/projects/{name}/tickets":
        return ok({ tickets, invalid: [] });
      case "/api/projects/{name}/runs/current":
        return ok(current);
      case "/api/projects/{name}/runs/{run_id}":
        return ok(runs.get(runId ?? 0));
      case "/api/projects/{name}/runs/{run_id}/events":
        return ok({ items: [], next_after: null, total: 0 });
      case "/api/projects/{name}/runs":
        return ok({ items: [], next_cursor: null });
      case "/api/projects/{name}/spec":
        return ok({ content: "# Objective" });
      case "/api/projects/{name}/settings":
        return Promise.resolve({
          data: { settings: { name: "demo" } },
          response: new Response(null, { headers: { ETag: '"e1"' } }),
        });
      case "/api/projects/{name}/tracker":
        return ok({
          kind: null,
          state: "off",
          pending: 0,
          last_error: null,
          last_synced_at: null,
          failed_at: null,
        });
      case "/api/agents":
        return ok({
          backends: [
            {
              name: "claude-code-cli",
              installed: true,
              logged_in: true,
              reason: null,
            },
          ],
          graphify: { state: "unavailable", version: null, size: null },
        });
      case "/api/settings":
        return ok({ secrets: { anthropic: { set: false, source: null } } });
    }
    throw new Error(`unexpected GET ${path}`);
  });
});

/** A draft plan the planner finished; approving it starts the acceptance-case writer,
 * a second `plan` run, still running when Approve's answer arrives. */
function draftPlan() {
  detail = project({
    draft: 2,
    next_ticket: null,
    idle: {
      code: "plan_not_approved",
      message: "approve the plan",
      ticket_ids: [],
    },
  });
  plan = { ...PLAN, state: "draft" };
  tickets = [ticket("T01", "draft"), ticket("T02", "draft")];
  current = currentOf(
    runOf({ id: 1, kind: "plan", ticket_id: "plan", status: "done" }),
    false,
  );
}

async function approve() {
  await userEvent.click(
    await screen.findByRole("button", { name: "Approve plan" }),
  );
  const dialog = screen.getByRole("dialog", { name: "Approve 2 tickets?" });
  await userEvent.click(
    within(dialog).getByRole("button", { name: "Approve 2 tickets" }),
  );
}

describe("after Approve plan", () => {
  it("clears planning and enables Run next and Run all, with no reload", async () => {
    draftPlan();
    POST.mockImplementation(() => {
      // The daemon's state once the approval is written.
      detail = project();
      plan = PLAN;
      tickets = [ticket("T01", "ready"), ticket("T02", "ready")];
      current = currentOf(
        runOf({ id: 2, kind: "plan", ticket_id: "plan", status: "running" }),
        false,
      );
      return ok({ approved: ["T01", "T02"] });
    });
    showPanel("/p/demo?tab=tickets");
    expect(await runNext()).toHaveAccessibleDescription(
      "Approve the plan first",
    );

    await approve();
    await emit(planRunStarted(2)); // the acceptance-case writer started

    await waitFor(async () => {
      expect(await runNext()).toBeEnabled();
    });
    expect(await runNext()).toHaveAccessibleName("Run next (T01)");
    expect(await runAll()).toBeEnabled();
    expect(screen.queryByText("Planner is running")).not.toBeInTheDocument();
    expect(screen.queryByText(/^Planning/)).not.toBeInTheDocument();
  });

  it("when the approval fails: Approving… clears, the error shows, nothing claims planning", async () => {
    draftPlan();
    POST.mockImplementation(() =>
      Promise.reject(
        new DaemonError({
          kind: "api",
          status: 409,
          code: "plan_invalid",
          message: "the plan has a cycle",
          field: null,
          etag: null,
          current: null,
        }),
      ),
    );
    showPanel("/p/demo?tab=tickets");
    await approve();

    expect(
      await screen.findByText(
        "Couldn't approve the plan: the plan has a cycle",
      ),
    ).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Approve plan" });
    expect(button).toBeEnabled();
    expect(button).not.toHaveAccessibleDescription("Approving…");
    expect(await runNext()).toHaveAccessibleDescription(
      "Approve the plan first",
    );
    expect(screen.queryByText("Planner is running")).not.toBeInTheDocument();
  });
});

describe("when a ticket run ends", () => {
  function running() {
    runs.set(7, runOf());
    current = currentOf(runs.get(7) ?? null, true);
  }
  /** The run ended; `active` is still set, as the run loop clears it after the event. */
  function ended(status: string, reason: string | null = null) {
    runs.set(7, runOf({ status, reason, ended_at: "2026-12-06T10:05:00Z" }));
    current = currentOf(runs.get(7) ?? null, true);
  }

  it("the Run tab and the header show the terminal status from the published event", async () => {
    running();
    showPanel("/p/demo?tab=run");
    expect(await screen.findByText(/^Running T01/)).toBeInTheDocument();

    ended("done");
    await emit(runStatus(7, "T01", "running", "done"));

    expect(await screen.findByText("Merged")).toBeInTheDocument();
    expect(screen.queryByText(/^Running T01/)).not.toBeInTheDocument();
    expect(await runAll()).toBeEnabled();
  });

  it("a run that fails ends as blocked, with its reason, and the controls come back", async () => {
    running();
    showPanel("/p/demo?tab=run");
    expect(await screen.findByText(/^Running T01/)).toBeInTheDocument();

    ended("blocked", "gates failed 3 times");
    await emit(runStatus(7, "T01", "running", "blocked"));

    expect(
      await screen.findByText("Blocked: gates failed 3 times"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/^Running T01/)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Pause" }),
    ).not.toBeInTheDocument();
  });

  it("opened after the run finished, it shows the end with no event", async () => {
    ended("done");
    showPanel("/p/demo?tab=run");
    expect(await screen.findByText("Merged")).toBeInTheDocument();
    expect(await runAll()).toBeEnabled();
    expect(screen.queryByText(/^Running T01/)).not.toBeInTheDocument();
    expect(listeners.size).toBeGreaterThan(0); // the stream is open, but sent nothing
  });

  it("a terminal event the closed app missed: reopened, it reads the end and resumes after the last seq", async () => {
    running();
    const view = showPanel("/p/demo?tab=run");
    expect(await screen.findByText(/^Running T01/)).toBeInTheDocument();
    await emit(runStatus(7, "T01", "running", "running")); // the last one it saw
    const seen = seq;
    view.unmount(); // the stream stops: the terminal event is never delivered

    ended("done");
    seq += 1; // published while the app was closed
    showPanel("/p/demo?tab=run");

    expect(await screen.findByText("Merged")).toBeInTheDocument();
    expect(screen.queryByText(/^Running T01/)).not.toBeInTheDocument();
    // The new stream asks the daemon to replay everything after what it last saw.
    const since = vi.mocked(subscribeEvents).mock.calls.at(-1)?.[0].since;
    expect(since).toBeGreaterThanOrEqual(seen);
  });
});

describe("an action in flight", () => {
  it("Cancel run: waiting while the daemon answers, cleared when it fails", async () => {
    runs.set(7, runOf());
    current = currentOf(runs.get(7) ?? null, true);
    let fail: (error: Error) => void = () => undefined;
    POST.mockImplementation(
      () =>
        new Promise((_resolve, reject) => {
          fail = reject;
        }),
    );
    showPanel("/p/demo?tab=run");
    await userEvent.click(
      await screen.findByRole("button", { name: "Cancel" }),
    );
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Cancel run",
      }),
    );
    expect(
      screen.getByRole("button", { name: "Pause" }),
    ).toHaveAccessibleDescription("Waiting for the daemon to answer");

    await act(async () => {
      fail(new Error("the daemon went away"));
      await Promise.resolve();
    });

    expect(await screen.findByText("the daemon went away")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pause" })).toBeEnabled();
  });

  it("dismissing the cancel confirm clears it and sends nothing", async () => {
    runs.set(7, runOf());
    current = currentOf(runs.get(7) ?? null, true);
    showPanel("/p/demo?tab=run");
    await userEvent.click(
      await screen.findByRole("button", { name: "Cancel" }),
    );
    const dialog = screen.getByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Keep going" }),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(POST).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Pause" })).toBeEnabled();
  });
});

describe("a plan and a ticket run at once", () => {
  it("the header follows the ticket, the panel the plan's own run", async () => {
    runs.set(7, runOf());
    current = currentOf(runs.get(7) ?? null, true);
    plan = {
      ...PLAN,
      state: "planning",
      run: {
        id: 8,
        attempt: 1,
        status: "running",
        reason: null,
        feature: null,
        started_at: "2026-12-06T10:01:00Z",
        ended_at: null,
      },
    };
    showPanel("/p/demo?tab=tickets");
    expect(await screen.findByText(/^Running T01/)).toBeInTheDocument();
    const panel = await screen.findByRole("region", { name: "Planning" });
    expect(
      within(panel).getByRole("button", { name: "Cancel planning" }),
    ).toBeEnabled();
    expect(screen.getByRole("button", { name: "Pause" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeEnabled();
    expect(screen.queryByText("Planner is running")).toBeNull();

    // The ticket's run ends; the panel stays, and the next ticket can run.
    runs.set(7, runOf({ status: "done", ended_at: "2026-12-06T10:05:00Z" }));
    current = currentOf(runs.get(7) ?? null, false);
    detail = project({ next_ticket: "T02" });
    await emit(runStatus(7, "T01", "running", "done"));
    expect(await runNext()).toBeEnabled();
    expect(screen.getByRole("region", { name: "Planning" })).toBeVisible();
  });
});

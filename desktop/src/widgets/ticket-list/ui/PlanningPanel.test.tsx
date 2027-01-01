import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Plan, UiSpec } from "@/entities/plan";
import type { ProjectDetail } from "@/entities/project";
import type { RunEvent } from "@/entities/run";
import type { Ticket, TicketStatus } from "@/entities/ticket";
import { api, DaemonError, subscribeEvents } from "@/shared/api";
import { Toaster } from "@/shared/ui";

import { TicketList } from "./TicketList";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return {
    ...actual,
    api: { GET: vi.fn(), POST: vi.fn() },
    subscribeEvents: vi.fn(),
  };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });
const refused = (message: string) =>
  Promise.reject(
    new DaemonError({
      kind: "api",
      status: 409,
      code: "conflict",
      message,
      field: null,
      etag: null,
      current: null,
    }),
  );

const START = Date.parse("2026-12-20T10:00:00Z");
const at = (seconds: number) => new Date(START + seconds * 1000).toISOString();
const XSS = "<img src=x onerror=pwn()>";

const PLAN_RUN: NonNullable<Plan["run"]> = {
  id: 9,
  attempt: 1,
  status: "running",
  reason: null,
  feature: null,
  started_at: at(0),
  ended_at: null,
};
const PLANNING: Plan = {
  state: "planning",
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
  run: PLAN_RUN,
};
const SPEC: UiSpec = {
  path: "/w/demo/UI.md",
  summary: "UI spec: 1 screen (1 new), 1 assumption",
  no_ui: null,
  sections: [
    { name: "Shell", text: "A header." },
    { name: "Assumptions", text: `- One user, ${XSS}` },
  ],
  screens: [
    {
      id: "demands",
      status: "new",
      route: "/demands",
      references: [],
      text: "A table of demands.",
    },
  ],
  raw: null,
  problems: [],
};

const onOpenUiSpec = vi.fn<() => void>();

let plan: Plan;
let tickets: Ticket[];
let events: RunEvent[];
let running: boolean;
let uiSpec: () => unknown;
let listeners: Set<(event: RunEvent) => void>;
let client: QueryClient;
let seq: number;

function event(
  seconds: number,
  type: string,
  data: Record<string, unknown>,
): RunEvent {
  seq += 1;
  return {
    seq,
    run_id: 9,
    attempt: 1,
    ticket: "plan",
    type,
    ts: at(seconds),
    data,
  };
}
const step = (
  seconds: number,
  name: string,
  state: string,
  extra: Record<string, unknown> = {},
) => event(seconds, "step", { step: name, state, ...extra });
const read = (seconds: number, path: string) =>
  event(seconds, "agent.tool_call", {
    id: `t${String(seconds)}`,
    name: "Read",
    input_summary: JSON.stringify({ file_path: path }),
  });

function ticket(id: string, status: TicketStatus): Ticket {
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
    body: "",
    done_when: [],
    activity: null,
  };
}

const PROJECT: ProjectDetail = {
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
};

function show() {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TicketList
        project={PROJECT}
        onOpen={vi.fn()}
        onAdd={vi.fn()}
        onNewWork={vi.fn()}
        onOpenBrief={vi.fn()}
        blockerFor={() => null}
        onOpenSpec={vi.fn()}
        onOpenUiSpec={onOpenUiSpec}
      />
      <Toaster />
    </QueryClientProvider>,
  );
}
const panel = () => screen.findByRole("region", { name: "Planning" });
const row = (name: string) =>
  document.querySelector(`[data-step="${name}"]`) as HTMLElement;
/** The daemon's next answer for the plan, as after one of its run's events. */
async function planIs(next: Plan) {
  plan = next;
  await act(() => client.invalidateQueries({ queryKey: ["tickets"] }));
}
async function send(...sent: RunEvent[]) {
  await act(async () => {
    for (const item of sent) {
      for (const listener of listeners) {
        listener(item);
      }
    }
    await vi.advanceTimersByTimeAsync(10);
  });
}
const tick = (seconds: number) =>
  act(() => vi.advanceTimersByTimeAsync(seconds * 1000));

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true, now: START + 10_000 });
  vi.clearAllMocks();
  seq = 0;
  plan = PLANNING;
  tickets = [];
  running = false;
  events = [
    step(0, "code_map", "running"),
    step(3, "code_map", "passed"),
    step(3, "ui_spec", "running"),
  ];
  uiSpec = () => ok(SPEC);
  listeners = new Set();
  vi.mocked(subscribeEvents).mockImplementation((_options, onEvent) => {
    listeners.add(onEvent);
    return () => {
      listeners.delete(onEvent);
    };
  });
  GET.mockImplementation((path) => {
    switch (path) {
      case "/api/projects/{name}/tickets":
        return ok({ tickets, invalid: [] });
      case "/api/projects/{name}/features":
        return ok({ features: [], invalid: [] });
      case "/api/projects/{name}/follow-ups":
        return ok({ items: [] });
      case "/api/projects/{name}/plan":
        return ok(plan);
      case "/api/projects/{name}/plan/ui-spec":
        return uiSpec();
      case "/api/projects/{name}/runs/{run_id}/events":
        return ok({ items: events, next_after: null, total: events.length });
      case "/api/projects/{name}/runs/current":
        return ok({
          active: running,
          run: running ? { kind: "ticket", status: "running" } : null,
          phases: [],
        });
      case "/api/agents":
        return ok({ backends: [{ installed: true, logged_in: true }] });
      case "/api/settings":
        return ok({ secrets: { anthropic: { set: false, source: null } } });
    }
    throw new Error(`unexpected GET ${path}`);
  });
});
afterEach(() => {
  vi.useRealTimers();
});
const user = () =>
  userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });

describe("where the panel is", () => {
  it("without tickets stands alone and open", async () => {
    show();
    expect(
      await within(await panel()).findByText("Reading the code"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Details" })).toBeNull();
    expect(screen.queryByPlaceholderText("Search tickets")).toBeNull();
    expect(screen.queryByText("No plan yet.")).toBeNull();
  });

  it("with tickets is one line above a usable list, and opens", async () => {
    tickets = [ticket("T01", "ready")];
    events.push(step(6, "ui_spec", "passed"), step(6, "plan", "running"));
    show();
    const line = await panel();
    expect(await within(line).findByText("· Drafting tickets")).toBeVisible();
    expect(line).toHaveTextContent(/· 0:1\d/);
    expect(within(line).queryByRole("list")).toBeNull();
    expect(screen.getByText("Title T01")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add ticket" })).toBeEnabled();
    const details = within(line).getByRole("button", { name: "Details" });
    expect(details).toHaveAttribute("aria-expanded", "false");
    await user().click(details);
    expect(within(line).getByLabelText("Planning steps")).toBeVisible();
  });

  it("shows the code map's step at work, and why there is no map", async () => {
    const note = (text: string) => ({
      ...step(1, "code_map", "running"),
      type: "run.phase",
      data: { phase: "code_map", text },
    });
    events = [
      step(0, "code_map", "running"),
      note("getting Graphify 0.9.92 (44 MB), once"),
    ];
    show();
    await panel();
    await screen.findByText("getting Graphify 0.9.92 (44 MB), once");
    await send(note("no code map: it broke"), step(3, "code_map", "skipped"));
    expect(row("code_map")).toHaveTextContent("no code map: it broke");
    expect(row("code_map")).not.toHaveTextContent("getting Graphify");
  });

  it("goes once the plan's run ended, though the plan still says planning", async () => {
    // T85: `planning` lasts until the planner's thread exits, just after its last event.
    tickets = [ticket("T01", "draft")];
    plan = { ...PLANNING, run: { ...PLAN_RUN, status: "done" } };
    show();
    expect(await screen.findByText("Title T01")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Planning" })).toBeNull();
  });

  it("while a ticket runs, only that run's rules apply", async () => {
    tickets = [ticket("T01", "running")];
    running = true;
    show();
    await panel();
    const add = screen.getByRole("button", { name: "Add ticket" });
    await waitFor(() => {
      expect(add).toHaveAccessibleDescription("Wait for the run to finish");
    });
  });

  it("keeps drafts readable, but not approvable, while re-planning", async () => {
    tickets = [ticket("T01", "draft")];
    show();
    await panel();
    for (const name of ["Approve plan", "Re-plan"]) {
      const button = screen.getByRole("button", { name });
      expect(button).toBeDisabled();
      expect(button).toHaveAccessibleDescription("Planner is running");
    }
  });
});

describe("the steps", () => {
  it("shows each state as a label, with times from the events", async () => {
    show();
    await panel();
    await waitFor(() => {
      expect(row("code_map")).toHaveTextContent("DoneReading the code0:03");
    });
    expect(row("ui_spec")).toHaveTextContent(/RunningWriting the UI spec0:07/);
    expect(row("plan")).toHaveTextContent("WaitingDrafting tickets");
    expect(row("plan")).not.toHaveTextContent(/\d:\d\d/);
  });

  it("has the stack first, only in a project that chooses one", async () => {
    events.unshift(
      step(-4, "stack", "running"),
      step(-2, "stack", "running", { attempt: 2 }),
      step(0, "stack", "passed", { attempt: 2 }),
    );
    const first = show();
    await panel();
    await waitFor(() => {
      expect(row("stack")).toHaveTextContent(
        "DoneChoosing the stacksecond try0:04",
      );
    });
    const listed = screen.getByLabelText("Planning steps").children;
    expect(listed[0]).toHaveAttribute("data-step", "stack");
    first.unmount();
    events = events.slice(3);
    show();
    await screen.findByText("Reading the code");
    expect(screen.queryByText("Choosing the stack")).toBeNull();
  });

  it("finds the commands first in code without a test command", async () => {
    events.unshift(step(-2, "setup", "running"), step(0, "setup", "passed"));
    show();
    await panel();
    await waitFor(() => {
      expect(row("setup")).toHaveTextContent("DoneFinding the commands0:02");
    });
    expect(screen.queryByText("Choosing the stack")).toBeNull();
  });

  it("counts every second, and is right again after mounting again", async () => {
    const first = show();
    await panel();
    await waitFor(() => {
      expect(row("ui_spec")).toHaveTextContent("0:07");
    });
    await tick(5);
    expect(row("ui_spec")).toHaveTextContent("0:12");
    first.unmount();
    await tick(60);
    show();
    await panel();
    await waitFor(() => {
      expect(row("ui_spec")).toHaveTextContent("1:12");
    });
  });

  it("follows the live events: a second try, then the next step", async () => {
    show();
    await panel();
    await waitFor(() => {
      expect(listeners.size).toBe(1);
    });
    await send(step(11, "ui_spec", "running", { attempt: 2 }));
    expect(row("ui_spec")).toHaveTextContent("second try");
    expect(row("ui_spec")).toHaveTextContent(/0:0[78]/); // still from its first try
    await send(step(12, "ui_spec", "passed"), step(12, "plan", "running"));
    expect(row("ui_spec")).toHaveTextContent("Done");
    expect(screen.getByRole("status")).toHaveTextContent(
      "Planning: Drafting tickets",
    );
  });

  it("says a reused UI spec was reused, and lets it be read", async () => {
    events = [
      step(0, "code_map", "passed"),
      step(1, "ui_spec", "skipped", { reused: "unchanged, reused" }),
      step(1, "plan", "running"),
    ];
    show();
    await panel();
    expect(await screen.findByText("unchanged, reused")).toBeInTheDocument();
    expect(row("ui_spec")).toHaveTextContent("Skipped");
    expect(await screen.findByText(SPEC.summary ?? "")).toBeInTheDocument();
  });

  it("a second's tick is not announced", async () => {
    show();
    await panel();
    const status = await screen.findByText("Planning: Writing the UI spec");
    expect(status).toHaveAttribute("role", "status");
    await tick(3);
    expect(status).toHaveTextContent(/^Planning: Writing the UI spec$/);
  });
});

describe("the latest activity", () => {
  it("waits for the first action, then lists the last five, newest first", async () => {
    show();
    await panel();
    expect(
      await screen.findByText("Waiting for the agent's first action"),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(listeners.size).toBe(1);
    });
    await send(
      ...[4, 5, 6, 7, 8].map((s) => read(s, `src/f${String(s)}.py`)),
      read(9, `/code/demo/src/${XSS}.py`),
    );
    const items = within(
      screen.getByRole("region", { name: "Latest activity" }),
    ).getAllByRole("listitem");
    expect(items).toHaveLength(5);
    expect(items[0]).toHaveTextContent(`Read src/${XSS}.py`);
    expect(items[0]).toHaveTextContent(/· \d s ago/);
    expect(items[4]).toHaveTextContent("Read src/f5.py");
    expect(document.querySelector("img")).toBeNull();
  });

  it("says it still works after a minute without an action", async () => {
    events.push(read(5, "a.py"));
    show();
    await panel();
    await screen.findByText("Read a.py");
    expect(screen.queryByText(/Still working/)).toBeNull();
    await tick(75);
    expect(
      screen.getByText(/^Still working · last action 1 min 2\d s ago$/),
    ).toBeInTheDocument();
  });

  it("leaves out the calls of an earlier step", async () => {
    events.push(
      read(5, "old.py"),
      step(6, "ui_spec", "passed"),
      step(6, "plan", "running"),
    );
    show();
    await panel();
    expect(
      await screen.findByText("Waiting for the agent's first action"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Read old.py")).toBeNull();
  });
});

describe("the UI spec in the panel", () => {
  beforeEach(() => {
    events.push(step(6, "ui_spec", "passed"), step(6, "plan", "running"));
  });

  it("shows the summary, the assumptions as text, and each screen", async () => {
    show();
    expect(await screen.findByText(SPEC.summary ?? "")).toBeInTheDocument();
    const assumptions = screen.getByRole("region", { name: "Assumptions" });
    expect(assumptions).toHaveTextContent(`One user, ${XSS}`);
    expect(document.querySelector("img")).toBeNull();
    const text = screen.getByText("A table of demands.");
    expect(text).not.toBeVisible();
    expect(screen.getByText("New")).toBeInTheDocument();
    expect(screen.getByText("/demands")).toBeInTheDocument();
    await user().click(screen.getByText("demands"));
    expect(text).toBeVisible();
  });

  it("without a UI gives the reason", async () => {
    uiSpec = () =>
      ok({ ...SPEC, no_ui: "It is a CLI tool.", screens: [], sections: [] });
    show();
    expect(await screen.findByText("No UI")).toBeInTheDocument();
    expect(screen.getByText("It is a CLI tool.")).toBeInTheDocument();
    expect(screen.queryByText("Assumptions")).toBeNull();
  });

  it("shows an unreadable spec raw, with its problems", async () => {
    uiSpec = () =>
      ok({
        ...SPEC,
        summary: null,
        sections: [],
        screens: [],
        raw: XSS,
        problems: [{ line: 3, message: "status is missing" }],
      });
    show();
    expect(
      await screen.findByText("Line 3: status is missing"),
    ).toBeInTheDocument();
    expect(screen.getByText(XSS)).toBeInTheDocument();
  });

  it("shows loading, then an error with Retry", async () => {
    let answer: (value: unknown) => void = () => undefined;
    uiSpec = () => new Promise((resolve) => (answer = resolve));
    show();
    expect(await screen.findByText("Loading the UI spec…")).toBeInTheDocument();
    uiSpec = () => ok(SPEC);
    answer(refused("no file"));
    expect(
      await screen.findByText("Couldn't load the UI spec: no file"),
    ).toBeInTheDocument();
    await user().click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(SPEC.summary ?? "")).toBeInTheDocument();
  });
});

describe("cancelling", () => {
  async function cancel() {
    await panel();
    await user().click(screen.getByRole("button", { name: "Cancel planning" }));
    const dialog = screen.getByRole("dialog", { name: "Cancel planning?" });
    expect(dialog).toHaveTextContent(
      "Your tickets stay as they are. A finished UI spec is kept.",
    );
    expect(POST).not.toHaveBeenCalled();
    await user().click(
      within(dialog).getByRole("button", { name: "Cancel planning" }),
    );
  }

  it("asks, says Cancelling… while it stops, then goes with a toast", async () => {
    POST.mockImplementation(() => ok({ id: 9 }));
    show();
    await cancel();
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/plan/cancel", {
      params: { path: { name: "demo" } },
    });
    expect(
      await screen.findByRole("button", { name: "Cancelling…" }),
    ).toBeDisabled();
    await planIs({
      ...PLANNING,
      state: "none",
      run: { ...PLAN_RUN, status: "cancelled", ended_at: at(20) },
    });
    expect(await screen.findByText("Planning cancelled")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Planning" })).toBeNull();
    expect(screen.queryByText(/Planning failed/)).toBeNull();
  });

  it("keeps the panel and says why when the daemon refuses", async () => {
    POST.mockImplementation(() => refused("no plan is being generated"));
    show();
    await cancel();
    expect(
      await screen.findByText(
        "Couldn't cancel planning: no plan is being generated",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Cancel planning" }),
    ).toBeEnabled();
  });
});

describe("after planning", () => {
  const failed = (id: number): Plan => ({
    ...PLANNING,
    state: "approved",
    run: { ...PLAN_RUN, id, status: "blocked", reason: `bad ${XSS}` },
  });

  it("links a failure that names UI.md to the UI spec", async () => {
    plan = failed(20);
    (plan.run as { reason: string }).reason = "UI.md has errors";
    show();
    await user().click(
      await screen.findByRole("button", { name: "Open UI spec" }),
    );
    expect(onOpenUiSpec).toHaveBeenCalledOnce();
  });

  it("a failure stays with Retry until it is dismissed", async () => {
    tickets = [ticket("T01", "ready")];
    plan = failed(21);
    POST.mockImplementation(() => ok({ run_id: 22 }));
    const first = show();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      `Planning failed: bad ${XSS}`,
    );
    const retry = screen.getByRole("button", { name: "Retry" });
    await waitFor(() => {
      expect(retry).toBeEnabled();
    });
    await user().click(retry);
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/plan/generate", {
      params: { path: { name: "demo" } },
    });
    await user().click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/Planning failed/)).toBeNull();
    first.unmount();
    show();
    expect(await screen.findByText("Title T01")).toBeInTheDocument();
    expect(screen.queryByText(/Planning failed/)).toBeNull();
  });

  it("a new plan takes the failure's place", async () => {
    plan = failed(31);
    show();
    expect(await screen.findByText(/Planning failed/)).toBeInTheDocument();
    await planIs(PLANNING);
    await panel();
    expect(screen.queryByText(/Planning failed/)).toBeNull();
  });

  it("the draft banner opens the UI spec in a dialog", async () => {
    tickets = [ticket("T01", "draft")];
    plan = { ...PLANNING, state: "draft", ticket_count: 1, run: null };
    show();
    await user().click(
      await screen.findByRole("button", { name: "Read UI spec" }),
    );
    const dialog = screen.getByRole("dialog", { name: "UI spec" });
    expect(within(dialog).getByText(SPEC.summary ?? "")).toBeVisible();
    await user().click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: "UI spec" })).toBeNull();
  });

  it("without a UI spec there is nothing to read", async () => {
    tickets = [ticket("T01", "draft")];
    plan = { ...PLANNING, state: "draft", ticket_count: 1, run: null };
    uiSpec = () => refused("'demo' has no UI spec yet");
    show();
    await screen.findByRole("button", { name: "Approve plan" });
    expect(screen.queryByRole("button", { name: "Read UI spec" })).toBeNull();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Plan } from "@/entities/plan";
import type { ProjectDetail } from "@/entities/project";
import type { Ticket, TicketStatus } from "@/entities/ticket";
import type { WorkBlocker } from "@/features/new-work";
import { api, DaemonError, type Schemas } from "@/shared/api";
import { Toaster } from "@/shared/ui";

import { TicketList } from "./TicketList";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn(), DELETE: vi.fn() } };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
const DELETE = vi.mocked(api.DELETE) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });

function ticket(
  id: string,
  status: TicketStatus,
  extra: Partial<Ticket["meta"]> = {},
  activity: Ticket["activity"] = null,
): Ticket {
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
      ...extra,
    },
    body: "## Done when\n\n- [ ] works\n",
    done_when: [{ text: "works", checked: false, check: null }],
    activity,
  };
}

const PLAN: Plan = {
  state: "approved",
  generated_at: "2026-11-06T10:00:00+00:00",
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
};

const DETAIL: Schemas["FeatureDetailView"] = {
  id: "F02",
  title: "Loan reminders",
  created: "2026-12-30",
  kind: "feature",
  text: "Remind readers.",
  happened: null,
  expected: null,
  steps: null,
  errors: [],
  state: "draft",
  approved: false,
  tickets: ["T03", "T04"],
  edited: [],
  plan_blocked: null,
  edit_blocked: null,
  discard_blocked: null,
};

let tickets: Ticket[];
let plan: Plan;

function project(extra: Partial<ProjectDetail> = {}): ProjectDetail {
  return {
    name: "demo",
    done: 0,
    total: tickets.length,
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

const onOpen = vi.fn<(id: string) => void>();
const onOpenSpec = vi.fn<() => void>();
const onOpenUiSpec = vi.fn<() => void>();
const onAdd = vi.fn<() => void>();
const onNewWork = vi.fn<() => void>();
const onOpenBrief = vi.fn<(id: string) => void>();
const blockerFor = vi.fn<(id: string | null) => WorkBlocker | null>();
let features: Schemas["FeatureList"];
let feature: () => unknown;
let running: boolean;
let followUps: () => unknown;

function show(detail: ProjectDetail = project()) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TicketList
        project={detail}
        onOpen={onOpen}
        onAdd={onAdd}
        onNewWork={onNewWork}
        onOpenBrief={onOpenBrief}
        blockerFor={blockerFor}
        onOpenSpec={onOpenSpec}
        onOpenUiSpec={onOpenUiSpec}
      />
    </QueryClientProvider>,
  );
}

const groups = () =>
  [...document.querySelectorAll("tbody[data-group]")].map((group) =>
    group.getAttribute("data-group"),
  );
const rows = () =>
  [...document.querySelectorAll("tr[data-ticket]")].map((row) =>
    row.getAttribute("data-ticket"),
  );

/** A draft plan of F02, with T03 and T04. */
function featureDraft() {
  plan = {
    ...PLAN,
    state: "draft",
    feature: "F02",
    ticket_count: 2,
    total_h: 4,
  };
  tickets = [
    ticket("T03", "draft", { feature: "F02" }),
    ticket("T04", "draft", { feature: "F02" }),
  ];
  features.features = [
    brief("F02", { title: "Loan reminders", tickets: ["T03", "T04"] }),
  ];
}

const brief = (
  id: string,
  extra: Partial<Schemas["FeatureView"]> = {},
): Schemas["FeatureView"] => ({
  id,
  kind: id.startsWith("B") ? "bug" : "feature",
  title: `Title of ${id}`,
  created: "2026-12-30",
  state: "draft",
  approved: false,
  tickets: [],
  ...extra,
});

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

describe("Tickets tab", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    tickets = [];
    plan = PLAN;
    running = false;
    followUps = () => ok({ items: [] });
    features = { features: [], invalid: [] };
    feature = () => ok(DETAIL);
    blockerFor.mockReturnValue(null);
    GET.mockImplementation((path) => {
      switch (path) {
        case "/api/projects/{name}/tickets":
          return ok({ tickets, invalid: [] });
        case "/api/projects/{name}/plan":
          return ok(plan);
        case "/api/projects/{name}":
          return ok(project());
        case "/api/projects/{name}/features":
          return ok(features);
        case "/api/projects/{name}/features/{feature_id}":
          return feature();
        case "/api/projects/{name}/follow-ups":
          return followUps();
        case "/api/projects/{name}/runs/current":
          return ok({
            active: running,
            run: running ? { kind: "ticket", status: "running" } : null,
            phases: [],
          });
        case "/api/agents":
          return ok({
            backends: [{ installed: true, logged_in: true }],
            graphify: { state: "unavailable", version: null, size: null },
          });
        case "/api/settings":
          return ok({ secrets: { anthropic: { set: false, source: null } } });
      }
      throw new Error(`unexpected GET ${path}`);
    });
  });

  it("shows each ticket's acceptance case count, also while the plan is reviewed", async () => {
    plan = { ...PLAN, state: "draft" };
    tickets = [
      { ...ticket("T01", "draft"), acceptance_cases: 3 },
      { ...ticket("T02", "draft"), acceptance_cases: 1 },
      ticket("T03", "draft"),
    ];
    show();
    const row = async (id: string) =>
      within(
        await screen
          .findByText(`Title ${id}`)
          .then((el) => el.closest("tr") as HTMLElement),
      );
    expect((await row("T01")).getByTitle(/Acceptance cases/).textContent).toBe(
      "3 cases",
    );
    expect((await row("T02")).getByTitle(/Acceptance cases/).textContent).toBe(
      "1 case",
    );
    expect((await row("T03")).queryByTitle(/Acceptance cases/)).toBeNull();
  });

  it("marks who stepped in: at most two chips in order, then +n", async () => {
    const marked = (
      id: string,
      status: TicketStatus,
      marks: NonNullable<Ticket["activity"]>["marks"],
    ) =>
      ticket(
        id,
        status,
        {},
        {
          attempts: 1,
          tokens: 0,
          cost_micro_usd: null,
          run_id: 1,
          reason: null,
          marks,
        },
      );
    tickets = [
      marked("T01", "ready", [
        "resolver",
        "unverified",
        "unblocked",
        "review_fixed",
      ]),
      marked("T02", "ready", ["unblocked", "review_fixed"]),
      marked("T03", "ready", ["resolver", "unblocked", "review_fixed"]),
      marked("T04", "ready", []),
      marked("T05", "done", ["resolver"]),
    ];
    show();
    const cell = async (id: string) =>
      (await screen.findByText(`Title ${id}`)).parentElement as HTMLElement;
    const chips = async (id: string) =>
      [...(await cell(id)).querySelectorAll(":scope > span")].map(
        (chip) => chip.textContent,
      );
    expect(await chips("T01")).toEqual([
      "Changed by resolver",
      "Merged unverified",
      "+2Unblocked by you, Fixed after review",
    ]);
    expect(await chips("T02")).toEqual([
      "Unblocked by you",
      "Fixed after review",
    ]);
    expect(await chips("T03")).toEqual([
      "Changed by resolver",
      "Unblocked by you",
      "+1Fixed after review",
    ]);
    expect(await chips("T04")).toEqual([]);

    const first = within(await cell("T01"));
    expect(first.getByText("Changed by resolver")).toHaveClass("text-warning");
    expect(first.getByText("Merged unverified")).toHaveClass("text-warning");
    expect(first.getByText("Merged unverified").querySelector("svg")).not.toBe(
      null,
    );
    expect(
      first.getByTitle("Unblocked by you, Fixed after review"),
    ).toBeVisible();
    const second = within(await cell("T02"));
    expect(second.getByText("Unblocked by you")).toHaveClass("text-ink-muted");
    expect(second.getByText("Fixed after review")).toHaveClass(
      "text-ink-muted",
    );
    await userEvent.click(second.getByText("Unblocked by you"));
    expect(onOpen).toHaveBeenCalledExactlyOnceWith("T02");

    await userEvent.click(screen.getByRole("button", { name: /Done/ }));
    expect(await chips("T05")).toEqual(["Fixed by resolver"]);
  });

  it("groups in order, hides empty groups, collapses Done and marks Next", async () => {
    tickets = [
      ticket("T01", "done"),
      ticket("T02", "ready"),
      ticket("T03", "ready"),
      ticket(
        "T04",
        "blocked",
        {},
        {
          attempts: 3,
          tokens: 182_000,
          cost_micro_usd: null,
          run_id: 4,
          reason: "gates failed 3 times",
          marks: [],
        },
      ),
      ticket(
        "T05",
        "awaiting_approval",
        {},
        {
          attempts: 1,
          tokens: 0,
          cost_micro_usd: 840_000,
          run_id: 5,
          reason: "diff 612 lines > 400",
          marks: [],
        },
      ),
      ticket("T06", "running"),
    ];
    show(project({ next_ticket: "T03" }));

    await screen.findByText("Title T02");
    expect(groups()).toEqual([
      "awaiting_approval",
      "blocked",
      "running",
      "ready",
      "done",
    ]);
    expect(rows()).toEqual(["T05", "T04", "T06", "T02", "T03"]); // Done collapsed
    const next = screen.getByText("Next").closest("tr");
    expect(next).toHaveAttribute("data-ticket", "T03");
    const blocked = within(
      document.querySelector('tr[data-ticket="T04"]') as HTMLElement,
    );
    expect(blocked.getByText("gates failed 3 times")).toBeInTheDocument();
    expect(blocked.getByText("182k tokens")).toBeInTheDocument();
    expect(blocked.getByText("Blocked")).toBeInTheDocument();
    expect(screen.getByText("diff 612 lines > 400")).toBeInTheDocument();
    expect(screen.getByText("$0.84")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Done/ }));
    expect(rows()).toContain("T01");
    expect(screen.getByRole("checkbox", { name: "Show done" })).toBeChecked();
  });

  it("starts with Draft, and opens a ticket on a row click", async () => {
    tickets = [ticket("T02", "ready"), ticket("T01", "draft")];
    show();
    await screen.findByText("Title T01");
    expect(groups()).toEqual(["draft", "ready"]);
    await userEvent.click(
      document.querySelector(
        'tr[data-ticket="T02"] td:nth-child(5)',
      ) as Element,
    );
    expect(onOpen).toHaveBeenCalledWith("T02");
  });

  it("draws met dependencies solid and unmet ones outlined", async () => {
    tickets = [
      ticket("T01", "done"),
      ticket("T02", "ready"),
      ticket("T03", "ready", { depends_on: ["T01", "T02"] }),
    ];
    show();
    const row = within(
      (await screen.findByText("Title T03")).closest("tr") as HTMLElement,
    );
    expect(
      row.getByRole("button", { name: "Open T01 (done)" }),
    ).toHaveAttribute("data-met", "true");
    const unmet = row.getByRole("button", { name: "Open T02 (not done yet)" });
    expect(unmet).toHaveAttribute("data-met", "false");
    await userEvent.click(unmet);
    expect(onOpen).toHaveBeenLastCalledWith("T02");
  });

  it("filters by search and phase, and Clear filters resets them", async () => {
    tickets = [
      ticket("T01", "ready", { title: "Repository and tooling" }),
      ticket("T02", "ready", { title: "Backend scaffold", phase: 1 }),
      ticket("T03", "ready", { title: "Frontend scaffold", phase: 1 }),
    ];
    show();
    await screen.findByText("Repository and tooling");

    await userEvent.type(screen.getByLabelText("Search tickets"), "scaffold");
    expect(rows()).toEqual(["T02", "T03"]);
    await userEvent.clear(screen.getByLabelText("Search tickets"));
    await userEvent.type(screen.getByLabelText("Search tickets"), "t01");
    expect(rows()).toEqual(["T01"]);
    await userEvent.clear(screen.getByLabelText("Search tickets"));
    await userEvent.selectOptions(screen.getByLabelText("Phase"), "1");
    expect(rows()).toEqual(["T02", "T03"]);

    await userEvent.type(screen.getByLabelText("Search tickets"), "nothing");
    expect(screen.getByText("No tickets match.")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Clear filters" }),
    );
    expect(rows()).toEqual(["T01", "T02", "T03"]);
    expect(screen.getByLabelText("Search tickets")).toHaveValue("");
    expect(screen.getByLabelText("Phase")).toHaveValue("");
  });

  it("shows the draft banner's counts, and Approve waits for the problems", async () => {
    tickets = [
      ticket("T07", "draft", { depends_on: ["T09"] }),
      ticket("T09", "draft", { depends_on: ["T07"] }),
      ticket("T12", "draft"),
    ];
    plan = {
      state: "draft",
      generated_at: new Date(Date.now() - 3 * 60_000).toISOString(),
      feature: null,
      ticket_count: 24,
      total_h: 61,
      problems: [
        {
          code: "cycle",
          message: "cycle: T07 → T09 → T07",
          ticket_ids: ["T07", "T09"],
        },
        {
          code: "missing_done_when",
          message: "T12 has no 'Done when'",
          ticket_ids: ["T12"],
        },
      ],
      warnings: [],
      missing_inputs: [],
      not_built: [],
      understood: [],
      stack: null,
      ui_commit: null,
      run: null,
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(banner).toHaveTextContent(
      "Draft plan · 24 tickets · 61 h · generated 3 min ago",
    );
    expect(banner).toHaveTextContent(
      "2 problems to fix before you can approve",
    );
    const approve = screen.getByRole("button", { name: "Approve plan" });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAccessibleDescription("Fix 2 problems first");
    expect(screen.getAllByText("In a cycle")).toHaveLength(2);

    await userEvent.click(
      screen.getByRole("button", { name: "Cycle T07 → T09 → T07" }),
    );
    expect(onOpen).toHaveBeenLastCalledWith("T07");
    await userEvent.click(
      screen.getByRole("button", { name: "T12 has no 'Done when'" }),
    );
    expect(onOpen).toHaveBeenLastCalledWith("T12");
  });

  it("lists unanchored criteria without blocking Approve", async () => {
    tickets = [ticket("T01", "draft"), ticket("T02", "draft")];
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 2,
      total_h: 4,
      warnings: [
        {
          code: "unanchored_criteria",
          message:
            "T02: no 'Done when' item names a concrete value; the planner needs: the peak delta for rev1 to rev2",
          ticket_ids: ["T02"],
        },
      ],
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(banner).toHaveTextContent(
      "1 ticket with no concrete expected value in Done when",
    );
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeEnabled();
    await userEvent.click(
      screen.getByRole("button", { name: /the planner needs: the peak delta/ }),
    );
    expect(onOpen).toHaveBeenLastCalledWith("T02");
  });

  it("lists undeclared interfaces apart, without blocking Approve (T83)", async () => {
    tickets = [ticket("T01", "draft"), ticket("T02", "draft")];
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 2,
      total_h: 4,
      warnings: [
        {
          code: "undeclared_interface",
          message: "T01 · Revisions: no interface declared",
          ticket_ids: ["T01"],
        },
      ],
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(banner).toHaveTextContent("1 ticket with no declared interface");
    expect(banner).not.toHaveTextContent("no concrete expected value");
    expect(
      screen.getByRole("list", { name: "Undeclared interfaces" }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeEnabled();
    await userEvent.click(
      screen.getByRole("button", { name: /T01 · Revisions: no interface/ }),
    );
    expect(onOpen).toHaveBeenLastCalledWith("T01");
  });

  it("blocks Approve on a rejected check and says once that old items are unvalidated", async () => {
    tickets = [ticket("T01", "draft"), ticket("T02", "draft")];
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 2,
      total_h: 4,
      problems: [
        {
          code: "invalid_check",
          message:
            'T01 item 2 "DECISIONS.md covers the choices": names DECISIONS.md, which SpoolHQ writes at merge',
          ticket_ids: ["T01"],
        },
      ],
      warnings: [
        {
          code: "unvalidated_checks",
          message:
            "T02: some 'Done when' items say nothing about how they are checked",
          ticket_ids: ["T02"],
        },
      ],
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(banner).toHaveTextContent("1 problem to fix before you can approve");
    const approve = screen.getByRole("button", { name: "Approve plan" });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAccessibleDescription("Fix 1 problem first");
    expect(
      within(
        screen.getByRole("list", { name: "Unvalidated checks" }),
      ).getAllByRole("listitem"),
    ).toHaveLength(1);
    expect(banner).toHaveTextContent("treated as checked by the diff");
    expect(banner).not.toHaveTextContent("no concrete expected value");
    await userEvent.click(
      screen.getByRole("button", { name: /names DECISIONS.md/ }),
    );
    expect(onOpen).toHaveBeenLastCalledWith("T01");
  });

  it("shows what to check in the UI spec without blocking Approve (T103)", async () => {
    tickets = [ticket("T01", "draft")];
    const message =
      "UI spec: 5 screens, 2 without an image, 3 assumptions. Check /w/demo/UI.md";
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 1,
      total_h: 2,
      warnings: [{ code: "ui_spec", message, ticket_ids: [] }],
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(within(banner).getByText(message)).toBeVisible();
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeEnabled();
    await userEvent.click(
      within(banner).getByRole("button", { name: "Open UI spec" }),
    );
    expect(onOpenUiSpec).toHaveBeenCalled();
  });

  it("shows what is wrong with the screens, and opens the ticket (T104)", async () => {
    tickets = [ticket("T01", "draft"), ticket("T02", "draft")];
    const warning = (code: string, message: string, ...ids: string[]) => ({
      code,
      message,
      ticket_ids: ids,
    });
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 2,
      total_h: 4,
      problems: [
        warning(
          "unknown_screen",
          "T01 names the screen 'demand', which UI.md doesn't have",
          "T01",
        ),
      ],
      warnings: [
        warning("uncovered_screens", "No ticket builds: compare, demands"),
        warning("ui_shell", "No ticket builds the app shell"),
        warning("ui_shell", "T02 has screens but doesn't depend on T01", "T02"),
      ],
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    for (const text of [
      "No ticket builds: compare, demands",
      "No ticket builds the app shell",
    ]) {
      expect(within(banner).getByText(text)).toBeVisible();
      expect(within(banner).queryByRole("button", { name: text })).toBeNull();
    }
    const shell = within(screen.getByRole("list", { name: "App shell" }));
    await userEvent.click(shell.getByRole("button", { name: /^T02 has/ }));
    expect(onOpen).toHaveBeenLastCalledWith("T02");
    await userEvent.click(
      screen.getByRole("button", { name: /names the screen 'demand'/ }),
    );
    expect(onOpen).toHaveBeenLastCalledWith("T01");
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeDisabled();
  });

  it("shows small tickets and unmatched deletions without blocking Approve (T125)", async () => {
    tickets = [ticket("T01", "draft"), ticket("T02", "draft")];
    const small =
      "14 tickets, 120 changed lines on average. Fewer, larger tickets cost less: each one pays for its own session, checks and review";
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 2,
      total_h: 4,
      warnings: [
        { code: "small_tickets", message: small, ticket_ids: [] },
        {
          code: "unmatched_deletions",
          message:
            "T02: allow_deletions matched no file when the plan was made: 'src/item*/**'",
          ticket_ids: ["T02"],
        },
      ],
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(within(banner).getByText(small)).toBeVisible();
    const deletions = within(
      screen.getByRole("list", { name: "Unmatched deletions" }),
    );
    await userEvent.click(deletions.getByRole("button", { name: /src\/item/ }));
    expect(onOpen).toHaveBeenLastCalledWith("T02");
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeEnabled();
  });

  it("shows what the planner understood, its own assumptions open", async () => {
    tickets = [ticket("T01", "draft")];
    const part = { part: "S1", text: "Show the late loans" };
    const assumed = "A loan is <b>late</b> from the next day.";
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 1,
      understood: [
        { text: assumed, kind: "assumed", parts: [part] },
        { text: "Only late loans show.", kind: "stated", parts: [part] },
      ],
    };
    show();

    const block = await screen.findByRole("region", {
      name: "What the planner understood",
    });
    expect(within(block).getByText(assumed)).toBeVisible();
    expect(
      within(block).getByRole("list", { name: "Assumed" }),
    ).toHaveTextContent("S1: Show the late loans");
    const stated = within(block).getByText("Only late loans show.");
    expect(stated).not.toBeVisible();
    await userEvent.click(within(block).getByText("Stated in the task (1)"));
    expect(stated).toBeVisible();
    expect(
      within(block)
        .getByText("Assumed")
        .compareDocumentPosition(within(block).getByText(/^Stated/)),
    ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);

    await userEvent.click(
      within(block).getByRole("button", { name: "Open Spec" }),
    );
    expect(onOpenSpec).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeEnabled();
  });

  it("shows no such block without entries, only the note", async () => {
    tickets = [ticket("T01", "draft")];
    const message = "The planner didn't say how it understood the task.";
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 1,
      warnings: [{ code: "not_understood", message, ticket_ids: [] }],
    };
    show();

    expect(await screen.findByText(message)).toBeVisible();
    expect(screen.queryByText("What the planner understood")).toBeNull();
  });

  it("shows what the comparison with the task found, and what isn't built", async () => {
    tickets = [ticket("T01", "draft"), ticket("T02", "draft")];
    plan = {
      ...plan,
      state: "draft",
      ticket_count: 2,
      total_h: 4,
      warnings: [
        {
          code: "uncovered_part",
          message: 'S3 isn\'t in coverage: "Export <b>loans</b>"',
          ticket_ids: [],
        },
        {
          code: "untested_interface",
          message: "T02: no item uses status= of GET /api/loans",
          ticket_ids: ["T02"],
        },
        {
          code: "no_data_value",
          message: "T01 reads data, but no item has a number from there",
          ticket_ids: ["T01"],
        },
        {
          code: "large_ticket",
          message: "T02 expects 3,000 changed lines, more than 2,500",
          ticket_ids: ["T02"],
        },
      ],
      not_built: [
        {
          part: "S7",
          text: "Publish it",
          why: "person",
          note: "Needs an account",
        },
        { part: "S8", text: "Fax", why: "out_of_scope", note: "Not asked yet" },
      ],
    };
    show();

    const parts = await screen.findByRole("list", {
      name: "Parts of the task without a check",
    });
    expect(parts).toHaveTextContent(
      'S3 isn\'t in coverage: "Export <b>loans</b>"',
    );
    expect(within(parts).queryByRole("button")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /status=/ }));
    expect(onOpen).toHaveBeenLastCalledWith("T02");
    const data = screen.getByRole("list", { name: "No value from the data" });
    await userEvent.click(within(data).getByRole("button"));
    expect(onOpen).toHaveBeenLastCalledWith("T01");
    const large = screen.getByRole("list", { name: "Large tickets" });
    await userEvent.click(within(large).getByRole("button"));
    expect(onOpen).toHaveBeenLastCalledWith("T02");
    const left = within(
      screen.getByRole("list", { name: "Not built by this plan" }),
    ).getAllByRole("listitem");
    expect(left.map((item) => item.textContent)).toEqual([
      "Only a person can do it · Publish it · Needs an account",
      "Out of scope · Fax · Not asked yet",
    ]);
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeEnabled();
  });

  it("approves a clean plan through the confirm", async () => {
    tickets = [
      ticket("T01", "draft", { review_required: true }),
      ticket("T02", "draft", { depends_on: ["T01"], phase: 1 }),
    ];
    plan = { ...PLAN, state: "draft", ticket_count: 2, total_h: 4 };
    POST.mockImplementation(() => ok({ approved: ["T01", "T02"] }));
    show();

    await userEvent.click(
      await screen.findByRole("button", { name: "Approve plan" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Approve 2 tickets?" });
    expect(within(dialog).getByText("2 in 2 phases")).toBeInTheDocument();
    expect(within(dialog).getByText("Title T01")).toBeInTheDocument(); // first up
    expect(POST).not.toHaveBeenCalled();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Approve 2 tickets" }),
    );
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/plan/approve", {
      params: { path: { name: "demo" } },
    });
  });

  it("names missing files, checks again, and confirms them on Approve (T131)", async () => {
    tickets = [ticket("T01", "draft"), ticket("T02", "draft")];
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 2,
      total_h: 4,
      warnings: [
        {
          code: "unrunnable_command",
          message: 'T02 item 1 names "just screenshots", which no gate runs',
          ticket_ids: ["T02"],
        },
      ],
      missing_inputs: [
        {
          path: "data/runs/<b>a</b>.csv",
          state: "missing",
          ticket_ids: ["T01", "T02"],
        },
        { path: "docs", state: "uncommitted", ticket_ids: ["T02"] },
      ],
    };
    show();
    const banner = within(
      await screen.findByRole("region", { name: "Draft plan" }),
    );
    expect(
      banner.getByText("2 files the tickets read aren't ready"),
    ).toBeVisible();
    const files = banner.getByRole("list", { name: "Missing files" });
    expect(within(files).getAllByRole("listitem")).toHaveLength(2);
    expect(files).toHaveTextContent(
      "data/runs/<b>a</b>.csv · missing · for T01, T02",
    );
    expect(files).toHaveTextContent(
      "docs · there, but not committed · for T02",
    );
    expect(
      banner.getByText("Add the file and commit it, then check again."),
    ).toBeVisible();
    expect(
      banner.getByRole("list", { name: "Commands nobody runs" }),
    ).toHaveTextContent("just screenshots");

    await userEvent.click(screen.getByRole("button", { name: "Approve plan" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(
      dialog.getByRole("list", { name: "Missing files" }),
    ).toHaveTextContent("data/runs/<b>a</b>.csv");
    await userEvent.click(dialog.getByRole("button", { name: "Keep going" }));

    plan = { ...plan, missing_inputs: [] };
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));
    await vi.waitFor(() => {
      expect(banner.queryByRole("list", { name: "Missing files" })).toBeNull();
    });
    expect(POST).not.toHaveBeenCalled();
  });

  it("shows the draft's stack, and says that approving applies it", async () => {
    tickets = [ticket("T01", "draft")];
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 1,
      total_h: 2,
      stack: {
        template: "fastapi-react",
        existing: false,
        summary: "FastAPI · React",
        reason: "The spec asks for <b>a web app</b>",
        commands: { test: "just test" },
        languages: [],
        dependencies: {},
        setup_ticket: null,
      },
    };
    POST.mockImplementation(() =>
      Promise.reject(
        new DaemonError({
          kind: "api",
          status: 409,
          code: "conflict",
          message: "justfile is in the way",
          field: null,
          etag: null,
          current: null,
        }),
      ),
    );
    show();
    render(<Toaster />);

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(banner).toHaveTextContent("Stack: fastapi-react");
    expect(banner).toHaveTextContent("FastAPI · React");
    expect(banner).toHaveTextContent("The spec asks for <b>a web app</b>");
    expect(banner).toHaveTextContent(
      "Approving the plan puts it into the repository and sets the commands. To use another stack, name it in the spec and re-plan.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Approve plan" }));
    const dialog = screen.getByRole("dialog", { name: "Approve 1 ticket?" });
    expect(dialog).toHaveTextContent(
      "SpoolHQ puts the fastapi-react template into the repository as one commit",
    );
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Approve 1 ticket" }),
    );
    expect(
      await screen.findByText(
        "Couldn't approve the plan: justfile is in the way",
      ),
    ).toBeInTheDocument();
  });

  it.each([
    [
      true,
      ["a.png", "b.png", "c.jpg"],
      "SpoolHQ commits the UI spec to docs/ui. It also commits 3 screenshots from docs/ui/references. They become part of the repository. The tickets become Ready.",
    ],
    [
      true,
      [],
      "SpoolHQ commits the UI spec to docs/ui. The tickets become Ready.",
    ],
    [
      false,
      ["a.png"],
      "SpoolHQ commits 1 screenshot from docs/ui/references. It becomes part of the repository. The tickets become Ready.",
    ],
  ])(
    "says what approving commits for the UI (spec %s, images %j)",
    async (spec, images, text) => {
      tickets = [ticket("T01", "draft")];
      plan = {
        ...PLAN,
        state: "draft",
        ticket_count: 1,
        total_h: 2,
        ui_commit: { spec, images, folder: "docs/ui/references" },
      };
      show();
      await userEvent.click(
        await screen.findByRole("button", { name: "Approve plan" }),
      );
      expect(
        screen.getByRole("dialog", { name: "Approve 1 ticket?" }),
      ).toHaveTextContent(text);
    },
  );

  it("shows a broken UI spec as a problem and an edited file as a warning", async () => {
    const problem =
      "UI.md has errors: the file is missing or empty. Fix it, or generate the plan again";
    const edited =
      "docs/ui/screens/demands.md was changed after SpoolHQ wrote it. Approving replaces it";
    tickets = [ticket("T01", "draft")];
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 1,
      total_h: 2,
      problems: [{ code: "ui_spec_invalid", message: problem, ticket_ids: [] }],
      warnings: [{ code: "ui_spec_edited", message: edited, ticket_ids: [] }],
    };
    show();
    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(within(banner).getByText(problem)).toBeInTheDocument();
    expect(within(banner).getByText(edited)).toBeInTheDocument();
    // Only next to the problem, which names UI.md.
    expect(
      within(banner).getAllByRole("button", { name: "Open UI spec" }),
    ).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Approve plan" })).toBeDisabled();
  });

  it("shows a new stack and its dependencies in the banner and the dialog", async () => {
    tickets = [ticket("T04", "draft")];
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 1,
      total_h: 2,
      stack: {
        template: null,
        existing: false,
        summary: "A command line tool on Typer",
        reason: "The spec asks for <b>a CLI</b>",
        commands: { test: "just test" },
        languages: ["python", "node"],
        dependencies: { python: ["typer", "pytest"], node: [] },
        setup_ticket: "T04",
      },
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    await userEvent.click(screen.getByRole("button", { name: "Approve plan" }));
    const dialog = screen.getByRole("dialog", { name: "Approve 1 ticket?" });
    for (const place of [banner, dialog]) {
      expect(place).toHaveTextContent("New stack");
      expect(place).toHaveTextContent("A command line tool on Typer");
      expect(place).toHaveTextContent("The spec asks for <b>a CLI</b>");
      expect(place).toHaveTextContent("Python: typer, pytest");
      expect(place).toHaveTextContent("Node: none");
      expect(place).toHaveTextContent(
        "Approving also approves these dependencies for the setup ticket T04.",
      );
      expect(place).not.toHaveTextContent("into the repository");
    }
  });

  it("says what the setup ticket of existing code adds, and with which packages", async () => {
    tickets = [ticket("T12", "draft")];
    plan = {
      ...PLAN,
      state: "draft",
      ticket_count: 1,
      total_h: 2,
      stack: {
        template: null,
        existing: true,
        summary: "Python with uv",
        reason: "There is <b>no linter</b>",
        commands: {
          install: "just install",
          lint: "just lint",
          test: "just test",
        },
        languages: ["python"],
        dependencies: { python: ["ruff"] },
        setup_ticket: "T12",
      },
    };
    show();

    const banner = await screen.findByRole("region", { name: "Draft plan" });
    await userEvent.click(screen.getByRole("button", { name: "Approve plan" }));
    const dialog = screen.getByRole("dialog", { name: "Approve 1 ticket?" });
    for (const place of [banner, dialog]) {
      expect(place).toHaveTextContent("Setup: T12 adds install, lint and test");
      expect(place).toHaveTextContent("There is <b>no linter</b>");
      expect(place).toHaveTextContent("Python: ruff");
      expect(place).toHaveTextContent(
        "Approving this plan approves these packages.",
      );
      expect(place).not.toHaveTextContent(/new stack|another stack/i);
    }
    cleanup();

    // A command that was set before is the user's own.
    plan = {
      ...plan,
      stack: plan.stack && {
        ...plan.stack,
        commands: {
          install: "make deps",
          lint: "just lint",
          test: "just test",
        },
      },
    };
    show();
    expect(
      await screen.findByText("Setup: T12 adds lint and test"),
    ).toBeVisible();
  });

  it("without a stack, says nothing about one", async () => {
    tickets = [ticket("T01", "draft")];
    plan = { ...PLAN, state: "draft", ticket_count: 1, total_h: 2 };
    show();
    const banner = await screen.findByRole("region", { name: "Draft plan" });
    expect(banner).not.toHaveTextContent("Stack");
  });

  it("Re-plan asks first", async () => {
    tickets = [ticket("T01", "draft")];
    plan = { ...PLAN, state: "draft", ticket_count: 1, total_h: 2 };
    POST.mockImplementation(() => ok({ run_id: 1 }));
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: "Re-plan" }),
    );
    const dialog = screen.getByRole("dialog", {
      name: "Re-plan from the spec?",
    });
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Re-plan" }),
    );
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/plan/generate", {
      params: { path: { name: "demo" } },
    });
  });

  it("without a spec, points to the Spec tab or to Add ticket", async () => {
    plan = { ...PLAN, state: "none" };
    show(project({ has_spec: false }));
    expect(
      await screen.findByText(
        "Write a spec and generate a plan, or add a ticket yourself.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Spec" }));
    expect(onOpenSpec).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Add ticket" }));
    expect(onAdd).toHaveBeenCalled();
  });

  it("has Add ticket in the toolbar", async () => {
    tickets = [ticket("T01", "ready")];
    show();
    const add = await screen.findByRole("button", { name: "Add ticket" });
    await userEvent.click(add);
    expect(onAdd).toHaveBeenCalledTimes(1);
  });

  it("disables Add ticket with its reason during a run", async () => {
    tickets = [ticket("T01", "running")];
    running = true;
    show();
    const add = await screen.findByRole("button", { name: "Add ticket" });
    await vi.waitFor(() => {
      expect(add).toBeDisabled();
    });
    expect(add).toHaveAccessibleDescription("Wait for the run to finish");
  });

  it("with a spec but no plan, offers Generate plan", async () => {
    plan = { ...PLAN, state: "none" };
    POST.mockImplementation(() => ok({ run_id: 1 }));
    show();
    expect(await screen.findByText("No plan yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add ticket" }));
    expect(onAdd).toHaveBeenCalled();
    const generate = await screen.findByRole("button", {
      name: "Generate plan",
    });
    await vi.waitFor(() => {
      expect(generate).toBeEnabled();
    });
    await userEvent.click(generate);
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/plan/generate", {
      params: { path: { name: "demo" } },
    });
  });

  describe("several blocked tickets", () => {
    const blocked = (id: string, reason: string, queued = false): Ticket => ({
      ...ticket(
        id,
        "blocked",
        {},
        {
          attempts: 1,
          tokens: 0,
          cost_micro_usd: null,
          run_id: 1,
          reason,
          marks: [],
        },
      ),
      unblock_queued: queued,
    });
    const openDialog = async () => {
      show();
      await userEvent.click(
        await screen.findByRole("button", { name: "Unblock several" }),
      );
      return within(
        screen.getByRole("dialog", { name: "Unblock several tickets" }),
      );
    };
    const box = (dialog: Pick<typeof screen, "getByRole">, name: RegExp) =>
      dialog.getByRole("checkbox", { name });

    beforeEach(() => {
      tickets = [
        blocked("T01", "no <b>model</b>\nmore"),
        blocked("T02", "gates failed"),
        blocked("T03", "no <b>model</b>\nother"),
      ];
    });

    it("one alone has no bar", async () => {
      tickets = tickets.slice(0, 1);
      show();
      await screen.findByText("Title T01");
      expect(screen.queryByText(/tickets are blocked/)).toBeNull();
    });

    it("groups them by the reason's first line; nothing is ticked at first", async () => {
      const dialog = await openDialog();
      expect(screen.getByText("3 tickets are blocked")).toBeInTheDocument();
      for (const name of [/T01/, /T02/, /T03/, /no <b>model/, /gates failed/]) {
        expect(box(dialog, name)).not.toBeChecked();
      }
      expect(box(dialog, /Reset retry count/)).toBeChecked();
      expect(box(dialog, /Then continue with Run all/)).toBeChecked();
      const send = dialog.getByRole("button", { name: "Unblock" });
      expect(send).toHaveAccessibleDescription("Choose a ticket first");

      await userEvent.click(box(dialog, /no <b>model/));
      expect(box(dialog, /T01/)).toBeChecked();
      expect(box(dialog, /T03/)).toBeChecked();
      expect(box(dialog, /T02/)).not.toBeChecked();
      await userEvent.click(box(dialog, /T01/));
      expect(box(dialog, /no <b>model/)).toBePartiallyChecked();
      await userEvent.click(box(dialog, /T02/));
      POST.mockReturnValue(ok({}));
      await userEvent.type(dialog.getByRole("textbox"), "the model is set");
      await userEvent.click(
        dialog.getByRole("button", { name: "Unblock 2 tickets" }),
      );
      expect(POST).toHaveBeenCalledWith("/api/projects/{name}/run/unblock", {
        params: { path: { name: "demo" } },
        body: {
          tickets: ["T02", "T03"],
          note: "the model is set",
          reset_retries: true,
          then: "run_all",
        },
      });
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).toBeNull();
      });
    });

    it("shows a refused ticket's reason at its row", async () => {
      POST.mockRejectedValue(
        new DaemonError({
          kind: "api",
          status: 409,
          code: "not_blocked",
          message: "T02: isn't blocked",
          field: null,
          etag: null,
          current: null,
          problems: [
            {
              code: "not_blocked",
              message: "isn't blocked",
              ticket_ids: ["T02"],
            },
          ],
        }),
      );
      const dialog = await openDialog();
      await userEvent.click(box(dialog, /T01/));
      await userEvent.click(box(dialog, /T02/));
      await userEvent.type(dialog.getByRole("textbox"), "go");
      await userEvent.click(
        dialog.getByRole("button", { name: "Unblock 2 tickets" }),
      );
      await waitFor(() => {
        expect(box(dialog, /T02/)).toHaveAccessibleDescription("isn't blocked");
      });
      expect(box(dialog, /T01/)).not.toHaveAccessibleDescription();
      expect(dialog.getByText(/^Nothing was unblocked/)).toBeInTheDocument();
    });

    it("a queued ticket waits for its turn and can be taken out", async () => {
      tickets = [blocked("T01", "x", true), blocked("T02", "x")];
      DELETE.mockReturnValue(ok(undefined));
      const dialog = await openDialog();
      expect(dialog.queryByText("Title T01")).toBeNull();
      expect(
        screen.getByText("Blocked · waits for its turn"),
      ).toBeInTheDocument();
      expect(
        screen.getByText("2 tickets are blocked · 1 in the queue"),
      ).toBeInTheDocument();
      await userEvent.click(
        screen.getByRole("button", {
          name: "Take out of the queue",
          hidden: true,
        }),
      );
      expect(DELETE).toHaveBeenCalledWith(
        "/api/projects/{name}/run/unblock/{ticket_id}",
        { params: { path: { name: "demo", ticket_id: "T01" } } },
      );
      expect(onOpen).not.toHaveBeenCalled();
    });
  });

  it("shows loading, then an error with Retry", async () => {
    let fail = true;
    GET.mockImplementation((path) => {
      if (path === "/api/projects/{name}/tickets" && fail) {
        return Promise.reject(
          new DaemonError({ kind: "not_running", port: 8765, message: "down" }),
        );
      }
      if (path === "/api/projects/{name}/follow-ups") {
        return followUps();
      }
      if (path === "/api/projects/{name}/features") {
        return ok(features);
      }
      return path === "/api/projects/{name}/plan"
        ? ok(plan)
        : ok({ tickets: [ticket("T01", "ready")], invalid: [] });
    });
    show();
    expect(screen.getByText("Loading tickets…")).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the tickets",
    );
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Title T01")).toBeInTheDocument();
  });

  it("lists the follow-ups collapsed, each opening its ticket", async () => {
    tickets = [ticket("T01", "ready")];
    let answer: (value: unknown) => void = vi.fn();
    followUps = () =>
      new Promise((resolve) => {
        answer = resolve;
      });
    show();
    expect(await screen.findByText("Loading follow-ups…")).toBeInTheDocument();
    const when = "Opens **it** while <b>loading</b>.";
    answer({
      data: {
        items: [
          {
            ticket_id: "T07",
            kind: "breaks",
            file: "form.tsx",
            location: "Form",
            against: { file: "list.tsx", location: "12" },
            problem: "Misses the preset.",
            when,
            fix: "Wait for the query.",
          },
        ],
      },
      response: new Response(),
    });
    const title = await screen.findByText("Follow-ups (1)");
    expect(title.closest("details")).not.toHaveAttribute("open");
    await userEvent.click(title);
    const list = within(screen.getByRole("list", { name: "Follow-ups" }));
    expect(list.getByText(when)).toBeVisible(); // plain text
    for (const text of ["form.tsx · Form", "list.tsx · 12", "Follow-up"]) {
      expect(list.getByText(text)).toBeInTheDocument();
    }
    await userEvent.click(list.getByRole("button", { name: "Open T07" }));
    expect(onOpen).toHaveBeenCalledWith("T07");
  });

  it("hides the follow-ups when there are none, and offers Retry on an error", async () => {
    tickets = [ticket("T01", "ready")];
    followUps = () =>
      Promise.reject(
        new DaemonError({ kind: "not_running", port: 8765, message: "down" }),
      );
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the follow-ups",
    );
    followUps = () => ok({ items: [] });
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => {
      expect(screen.queryByText(/follow-ups/i)).toBeNull();
    });
    expect(screen.getByText("Title T01")).toBeInTheDocument();
  });

  describe("features in the Tickets tab", () => {
    const user = userEvent;
    const button = (name: string) => screen.findByRole("button", { name });
    /** Once what goes is read. */
    const confirm = async () => {
      await waitFor(() => {
        expect(
          screen.getByRole("button", { name: "Discard F02" }),
        ).toBeEnabled();
      });
      await user.click(screen.getByRole("button", { name: "Discard F02" }));
    };
    const planned = (feature_id: string) => [
      "/api/projects/{name}/features/{feature_id}/plan",
      { params: { path: { name: "demo", feature_id } } },
    ];

    beforeEach(() => {
      POST.mockImplementation(() => ok({ run_id: 1 }));
    });

    it("offers New work in the toolbar, also while a ticket runs", async () => {
      tickets = [ticket("T01", "running")];
      running = true;
      show(project({ first_plan: false }));
      await user.click(await button("New work"));
      expect(onNewWork).toHaveBeenCalled();
      expect(await button("Add ticket")).toBeDisabled();
    });

    it("offers New work in the empty state, and not before the first plan", async () => {
      show(project({ first_plan: false }));
      await user.click(await button("New work"));
      expect(onNewWork).toHaveBeenCalled();
      expect(
        screen.queryByRole("button", { name: "Generate plan" }),
      ).toBeNull();
    });

    it("offers no New work before the first plan", async () => {
      show(project({ first_plan: true }));
      await button("Generate plan");
      expect(screen.queryByRole("button", { name: "New work" })).toBeNull();
    });

    it("lists the saved briefs with their actions", async () => {
      features.features = [brief("F01"), brief("F02", { tickets: ["T01"] })];
      tickets = [ticket("T01", "done")];
      show(project({ first_plan: false }));
      const saved = within(
        await screen.findByRole("region", { name: "Saved, not planned" }),
      );
      expect(saved.getByText("Title of F01")).toBeInTheDocument();
      expect(saved.queryByText("Title of F02")).toBeNull();
      await user.click(saved.getByRole("button", { name: "Edit F01" }));
      expect(onOpenBrief).toHaveBeenCalledWith("F01");
      await user.click(saved.getByRole("button", { name: "Plan F01" }));
      expect(POST).toHaveBeenCalledWith(...planned("F01"));
    });

    it("plans a saved bug like a feature", async () => {
      features.features = [brief("F01"), brief("B01")];
      show(project({ first_plan: false }));
      await user.click(await button("Plan B01"));
      expect(POST).toHaveBeenCalledWith(...planned("B01"));
      expect(blockerFor).toHaveBeenCalledWith("B01");
    });

    it("says why a saved brief can't be planned, with the way there", async () => {
      const go = vi.fn();
      blockerFor.mockReturnValue({ reason: "Wait", link: "Go there", go });
      features.features = [brief("F01")];
      show(project({ first_plan: false }));
      const plan = await button("Plan F01");
      expect(plan).toBeDisabled();
      expect(plan).toHaveAccessibleDescription("Wait");
      await user.click(await button("Go there"));
      expect(go).toHaveBeenCalled();
    });

    it("offers no way to the tab it is in", async () => {
      blockerFor.mockReturnValue({
        reason: "Planner is running",
        link: "Show the tickets",
        inTickets: true,
        go: vi.fn(),
      });
      features.features = [brief("F01")];
      show(project({ first_plan: false }));
      expect(await button("Plan F01")).toHaveAccessibleDescription(
        "Planner is running",
      );
      expect(
        screen.queryByRole("button", { name: "Show the tickets" }),
      ).toBeNull();
    });

    it("shows briefs that can't be read, and discards where there is an id", async () => {
      features.invalid = [
        {
          id: "F03",
          kind: "feature",
          file_name: null,
          errors: ["The brief of F03 is gone"],
        },
        {
          id: null,
          kind: "bug",
          file_name: "x.md",
          errors: ["the name has no id"],
        },
      ];
      show(project({ first_plan: false }));
      expect(await screen.findByText("The brief of F03 is gone")).toBeVisible();
      expect(screen.getByText("the name has no id")).toBeVisible();
      expect(screen.getAllByRole("button", { name: /^Discard/ })).toHaveLength(
        1,
      );
    });

    it("says when the saved work can't be loaded", async () => {
      const before = GET.getMockImplementation() as Handler;
      GET.mockImplementation((path, init) =>
        path === "/api/projects/{name}/features"
          ? refused("locked")
          : before(path, init),
      );
      show(project({ first_plan: false }));
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Couldn't load the saved work: locked",
      );
    });

    it("names the feature in the banner, and plans it again after asking", async () => {
      featureDraft();
      show(project({ first_plan: false }));
      const banner = within(
        await screen.findByRole("region", { name: "Draft plan" }),
      );
      expect(banner.getByText(/Loan reminders/)).toHaveTextContent(
        "F02 · Loan reminders · 2 draft tickets",
      );
      await user.click(
        banner.getByRole("button", { name: "Open the brief of F02" }),
      );
      await user.click(banner.getByRole("button", { name: "Edit brief" }));
      expect(onOpenBrief.mock.calls).toEqual([["F02"], ["F02"]]);

      await user.click(banner.getByRole("button", { name: "Re-plan" }));
      const dialog = screen.getByRole("dialog", { name: "Plan F02 again?" });
      expect(dialog).toHaveTextContent(
        "The draft tickets of F02 that you haven't edited are replaced",
      );
      await user.click(within(dialog).getByRole("button", { name: "Re-plan" }));
      expect(POST).toHaveBeenCalledWith(...planned("F02"));
    });

    it("Retry plans the same feature again", async () => {
      const run = {
        id: 3,
        attempt: 1,
        status: "blocked",
        reason: "no tickets",
        feature: "F02",
        started_at: "2026-12-31T10:00:00Z",
        ended_at: "2026-12-31T10:01:00Z",
      };
      plan = { ...PLAN, run };
      show(project({ first_plan: false }));
      expect(
        await screen.findByText("Planning F02 failed: no tickets"),
      ).toBeVisible();
      await user.click(await button("Retry"));
      expect(POST).toHaveBeenCalledWith(...planned("F02"));
    });

    it.each([[[]], [["T04"]], [["T03", "T04"]], [["T04", "UI.md"]]])(
      "asks before it discards, with %j edited",
      async (edited: string[]) => {
        featureDraft();
        feature = () => ok({ ...DETAIL, edited });
        show(project({ first_plan: false }));
        await user.click(await button("Discard"));
        const dialog = within(
          await screen.findByRole("dialog", { name: "Discard F02?" }),
        );
        const gone = within(
          await dialog.findByRole("list", { name: "What goes" }),
        );
        const others = ["T03", "T04"].filter((id) => !edited.includes(id));
        expect(
          gone.getAllByRole("listitem").map((item) => item.textContent),
        ).toEqual([
          "F02Loan reminders",
          ...others.map((id) => `${id}Title ${id}`),
        ]);
        const changed = dialog.queryByRole("list", { name: "Edited drafts" });
        expect(changed?.children.length ?? 0).toBe(edited.length);
        for (const id of edited) {
          expect(changed).toHaveTextContent(
            id === "UI.md" ? "UI.mdThe UI spec" : `${id}Title ${id}`,
          );
        }
        expect(
          dialog.getByText(/Screenshots stay in the repository/),
        ).toBeVisible();
        await confirm();
        expect(POST).toHaveBeenCalledWith(
          "/api/projects/{name}/features/{feature_id}/discard",
          {
            params: { path: { name: "demo", feature_id: "F02" } },
            body: { edited },
          },
        );
        await waitFor(() => {
          expect(screen.queryByRole("dialog")).toBeNull();
        });
      },
    );

    it("shows the new list and asks again when the drafts changed meanwhile", async () => {
      featureDraft();
      let edited: string[] = [];
      feature = () => ok({ ...DETAIL, edited });
      POST.mockImplementationOnce(() => {
        edited = ["T04"];
        return refused("The drafts of F02 changed. Look at them again");
      });
      show(project({ first_plan: false }));
      await user.click(await button("Discard"));
      await confirm();
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "The drafts of F02 changed. Look at them again",
      );
      expect(
        await screen.findByRole("list", { name: "Edited drafts" }),
      ).toHaveTextContent("Title T04");
      await confirm();
      expect(POST).toHaveBeenLastCalledWith(
        expect.stringContaining("/discard"),
        expect.objectContaining({ body: { edited: ["T04"] } }),
      );
    });

    it("says why a feature can't be discarded", async () => {
      featureDraft();
      feature = () => ok({ ...DETAIL, discard_blocked: "T09 depends on T03" });
      show(project({ first_plan: false }));
      await user.click(await button("Discard"));
      await waitFor(() => {
        expect(
          screen.getByRole("button", { name: "Discard F02" }),
        ).toHaveAccessibleDescription("T09 depends on T03");
      });
    });
  });
});

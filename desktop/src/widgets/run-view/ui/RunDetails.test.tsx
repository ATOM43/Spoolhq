import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  api,
  DaemonError,
  subscribeEvents,
  type EventEnvelope,
  type Schemas,
} from "@/shared/api";

import { RunView } from "./RunView";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn() }, subscribeEvents: vi.fn() };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });
const apiError = (status: number, code: string) =>
  Promise.reject(
    new DaemonError({
      kind: "api",
      status,
      code,
      message: code,
      field: null,
      etag: null,
      current: null,
    }),
  );

const XSS = "<script>alert(1)</script> [x](javascript:alert(1))";

const GATES: Schemas["GatesReport"] = {
  passed: false,
  stopped: null,
  results: [
    {
      name: "install",
      command: "just install",
      state: "passed",
      duration_ms: 12_000,
      output: "",
      first_failure_line: null,
      truncated: false,
    },
    {
      name: "lint",
      command: "just lint",
      state: "passed",
      duration_ms: 4_000,
      output: XSS,
      first_failure_line: null,
      truncated: false,
    },
    {
      name: "test",
      command: "just test",
      state: "failed",
      duration_ms: 41_000,
      output: `collected 3 items\n${XSS}\nFAILED tests/test_a.py::test_b\n1 failed`,
      first_failure_line: 2,
      truncated: true,
    },
    {
      name: "file_size",
      command: "max 500 lines per file",
      state: "passed",
      duration_ms: 10,
      output: "",
      first_failure_line: null,
      truncated: false,
    },
    {
      name: "test_guard",
      command: "test guard",
      state: "passed",
      duration_ms: 3,
      output: "Coverage passed, 0.7 points to spare: measured 90.9%",
      first_failure_line: null,
      truncated: false,
    },
    {
      name: "secret_scan",
      command: "secret scan",
      state: "passed",
      duration_ms: 2,
      output: "",
      first_failure_line: null,
      truncated: false,
    },
  ],
};

const REVIEW = (
  verdict: Schemas["ReviewReport"]["verdict"],
): Schemas["ReviewReport"] => ({
  verdict,
  rule: "item 2 is not met; item 3 could not be checked",
  summary: "",
  stopped: null,
  items: [
    {
      text: "Migrations run",
      result: "met",
      reason:
        'checked by the gates: acceptance passed, case "Migrations apply cleanly"',
      evidence: [{ file: "db/migrate.py", location: "12-40" }],
      downgraded: null,
    },
    {
      text: "Rollback works",
      result: "not_met",
      reason: XSS,
      evidence: [{ file: XSS, location: "down" }],
      downgraded: null,
    },
    {
      text: "It is fast",
      result: "not_checked",
      reason:
        'the run note says so\n\n(partly checked by the gates: acceptance passed, case "Timing", proving 1 of 2 assertions)',
      evidence: [],
      downgraded: "the reviewer said met, but it named no file",
    },
  ],
  scope_findings: [{ file: "backend/api.py", reason: XSS }],
  ignored: ["the reviewer stated a verdict (approve); code computes it"],
});

const DIFF: Schemas["DiffReport"] = {
  truncated: true,
  files: [
    {
      path: "src/app.py",
      old_path: null,
      status: "modified",
      additions: 2,
      deletions: 1,
      binary: false,
      truncated: false,
      patch: `@@ -1,2 +1,3 @@\n keep\n-${XSS}\n+new one\n+new two`,
    },
    {
      path: "src/new_name.py",
      old_path: "src/old_name.py",
      status: "renamed",
      additions: 0,
      deletions: 0,
      binary: false,
      truncated: false,
      patch: "",
    },
    {
      path: "logo.png",
      old_path: null,
      status: "added",
      additions: 0,
      deletions: 0,
      binary: true,
      truncated: false,
      patch: "",
    },
    {
      path: "big.py",
      old_path: null,
      status: "added",
      additions: 2000,
      deletions: 0,
      binary: false,
      truncated: true,
      patch: [
        "@@ -0,0 +1,2000 @@",
        ...Array.from({ length: 80 }, (_, i) => `+line ${String(i)}`),
      ].join("\n"),
    },
  ],
};

let reports: Partial<Record<"gates" | "review" | "diff", unknown>>;
let stored: EventEnvelope[];
let listeners: Set<(event: EventEnvelope) => void>;
let seq: number;

function ev(type: string, data: Record<string, unknown>): EventEnvelope {
  seq += 1;
  return {
    seq,
    run_id: 7,
    attempt: 1,
    ticket: "T15",
    type,
    ts: new Date(Date.UTC(2026, 10, 7, 14, 0, seq)).toISOString(),
    data,
  };
}
const step = (name: string, state: string, extra = {}) =>
  ev("step", { step: name, state, attempt: 1, ...extra });

async function emit(...events: EventEnvelope[]) {
  await act(async () => {
    for (const event of events) {
      for (const listener of [...listeners]) {
        listener(event);
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  });
}

const RUN = {
  id: 7,
  kind: "ticket",
  ticket_id: "T15",
  status: "running",
  reason: null,
  started_at: "2026-11-07T14:00:00Z",
  ended_at: null,
  reset_at: null,
  progress_note: null,
  attempts: [
    {
      number: 1,
      kind: "initial",
      status: "running",
      backend: null,
      model: null,
      input_tokens: 0,
      output_tokens: 0,
      cost_micro_usd: null,
      started_at: "2026-11-07T14:00:00Z",
      ended_at: null,
      never_started: false,
    },
  ],
};

function wrap(ui: React.ReactNode) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      {ui}
    </QueryClientProvider>,
  );
}

async function showLive() {
  wrap(
    <RunView
      project="demo"
      runId={7}
      since={0}
      next={null}
      onViewNext={() => undefined}
      onOpenTicket={() => undefined}
      onShowPast={() => undefined}
      runNext={null}
    />,
  );
  await screen.findByRole("region", { name: "Details" });
}

const details = () => screen.getByRole("region", { name: "Details" });
const tab = (name: RegExp) =>
  userEvent.click(within(details()).getByRole("tab", { name }));
const artifactCalls = (name: string) =>
  GET.mock.calls.filter(([path]) => path.endsWith(`/${name}`)).length;

beforeEach(() => {
  vi.clearAllMocks();
  seq = 0;
  reports = {};
  listeners = new Set();
  stored = [];
  vi.mocked(subscribeEvents).mockImplementation((_options, onEvent) => {
    listeners.add(onEvent);
    return () => {
      listeners.delete(onEvent);
    };
  });
  GET.mockImplementation((path) => {
    const artifact = /attempts\/\{number\}\/(gates|review|diff)$/.exec(path);
    if (artifact) {
      const report = reports[artifact[1] as "gates" | "review" | "diff"];
      return report === undefined ? apiError(404, "not_ready") : ok(report);
    }
    switch (path) {
      case "/api/projects/{name}/runs/{run_id}":
        return ok(RUN);
      case "/api/projects/{name}/runs/{run_id}/events":
        return ok({ items: stored, next_after: null, total: stored.length });
      case "/api/projects/{name}/tickets":
        return ok({ tickets: [], invalid: [] });
      case "/api/projects/{name}/settings":
        return ok({ settings: { limits: {} } });
    }
    throw new Error(`unexpected GET ${path}`);
  });
});

describe("Gates panel", () => {
  it("goes from before, to running with the rows so far, to the failed gate open at its line", async () => {
    stored = [step("implement", "running")];
    await showLive();
    expect(
      await within(details()).findByText("Gates run after the agent finishes."),
    ).toBeInTheDocument();

    await emit(
      step("implement", "passed"),
      step("gates", "running", {
        gate: "test",
        command: "just test",
        done: [
          {
            name: "install",
            command: "just install",
            status: "passed",
            duration_ms: 12_000,
          },
          {
            name: "lint",
            command: "just lint",
            status: "passed",
            duration_ms: 4_000,
          },
        ],
      }),
    );
    const list = within(details()).getByRole("list", { name: "Gates" });
    expect(within(list).getAllByText("Passed")).toHaveLength(2);
    expect(within(list).getByText(/^Running/)).toHaveTextContent(
      "Running just test…",
    );
    const before = artifactCalls("gates");

    reports.gates = GATES;
    await emit(step("gates", "failed"));
    await waitFor(() => {
      expect(within(details()).getByText("Failed")).toBeInTheDocument();
    });
    expect(artifactCalls("gates")).toBe(before + 1); // refetched once, on the step's end
    const failed = within(details()).getByRole("button", { name: /just test/ });
    expect(failed).toHaveAttribute("aria-expanded", "true");
    expect(failed).toHaveTextContent("41s");
    const mark = details().querySelector("[data-failure]");
    expect(mark).toHaveTextContent("FAILED tests/test_a.py::test_b");
    expect(mark).toHaveTextContent("First failure:");
    expect(within(details()).getByText(/Output trimmed/)).toBeInTheDocument();
    // Passed rows with output are closed; a click opens them.
    const lint = within(details()).getByRole("button", { name: /just lint/ });
    expect(lint).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(lint);
    expect(lint).toHaveAttribute("aria-expanded", "true");
    // The built-in file-size gate is its own row.
    expect(within(details()).getByText("File size")).toBeInTheDocument();
    expect(
      within(details()).getByText("max 500 lines per file"),
    ).toBeInTheDocument();
    // So are the test guard and the secret scan.
    expect(within(details()).getByText("Test guard")).toBeInTheDocument();
    expect(within(details()).getByText("Secret scan")).toBeInTheDocument();
    // Untrusted output stays text.
    expect(details().querySelector("script, a")).toBeNull();
    expect(within(details()).getAllByText(XSS).length).toBeGreaterThan(0);
  });

  const COVERAGE: Schemas["CoverageReport"] = {
    state: "passed",
    measured: 98.8,
    mark: 99.4,
    merges: 5,
    tolerance: 1,
    floor: 85,
    lowest: 98.4,
    text: "Coverage passed",
  };

  it.each<[string, Partial<Schemas["CoverageReport"]>, string]>([
    [
      "a pass within the tolerance, with the room left",
      {},
      "Coverage passed0.4 points to spareMeasured 98.8%High-water mark 99.4% (best of the last 5 merges)Tolerance 1 pointsFloor 85%",
    ],
    [
      "a failure, with what it needs",
      { state: "failed", measured: 98.3 },
      "Coverage failedneeds at least 98.4%Measured 98.3%High-water mark 99.4% (best of the last 5 merges)Tolerance 1 pointsFloor 85%",
    ],
    [
      "a mark from a single merge",
      { merges: 1 },
      "Coverage passed0.4 points to spareMeasured 98.8%High-water mark 99.4% (the last merge)Tolerance 1 pointsFloor 85%",
    ],
    [
      "a check from before the window",
      { merges: null },
      "Coverage passed0.4 points to spareMeasured 98.8%High-water mark 99.4%Tolerance 1 pointsFloor 85%",
    ],
    [
      "a project with no mark yet",
      { mark: null, lowest: 85 },
      "Coverage passed13.8 points to spareMeasured 98.8%High-water mark none yetTolerance 1 pointsFloor 85%",
    ],
    [
      "why nothing was measured",
      { state: "not_checked", measured: null, text: XSS },
      `Coverage not checked${XSS}`,
    ],
  ])("shows the coverage check: %s", async (_, change, text) => {
    reports.gates = { ...GATES, coverage: { ...COVERAGE, ...change } };
    stored = [step("gates", "failed")];
    await showLive();
    expect(
      await within(details()).findByRole("group", { name: "Coverage" }),
    ).toHaveTextContent(text);
  });

  it("shows a not-checked acceptance gate open, with its icon, label and reason", async () => {
    const reason =
      "not checked: the project does not keep its state under SPOOLHQ_DATA_DIR";
    reports.gates = {
      ...GATES,
      passed: true,
      results: [
        {
          name: "acceptance",
          command: "acceptance cases",
          state: "not_checked",
          duration_ms: 900,
          output: `${reason}\ndata directory: SPOOLHQ_DATA_DIR=/tmp/x`,
          first_failure_line: null,
          truncated: false,
        },
      ],
    };
    stored = [step("gates", "passed")];
    await showLive();
    const row = await within(details()).findByRole("button", {
      name: /acceptance cases.*Not checked/,
    });
    expect(row).toHaveAttribute("aria-expanded", "true");
    expect(
      within(details()).getByText(reason, { exact: false }),
    ).toBeInTheDocument();
  });

  it("shows a bug proof that couldn't be decided, open and as text", async () => {
    const output = `No test is changed\n\n${XSS}`;
    reports.gates = {
      ...GATES,
      passed: true,
      results: [
        {
          name: "bug_proof",
          command: "bug proof",
          state: "not_checked",
          duration_ms: 0,
          output,
          first_failure_line: null,
          truncated: false,
        },
      ],
    };
    stored = [step("gates", "passed")];
    await showLive();
    const row = await within(details()).findByRole("button", {
      name: /Bug proof.*bug proof.*Not checked/,
    });
    expect(row).toHaveAttribute("aria-expanded", "true");
    expect(details()).toHaveTextContent("No test is changed");
    expect(details().querySelector("script, a")).toBeNull();
  });

  it("shows the pages the app shell gate judged, with its notes as text", async () => {
    const output = `✓ /books (screen 'books')\nnote: /a (screen 'a') has other links: '${XSS}'`;
    reports.gates = {
      ...GATES,
      passed: true,
      results: [
        {
          name: "ui_shell",
          command: "app shell on every page",
          state: "passed",
          duration_ms: 0,
          output,
          first_failure_line: null,
          truncated: false,
        },
      ],
    };
    stored = [step("gates", "passed")];
    await showLive();
    const row = await within(details()).findByRole("button", {
      name: /App shell.*app shell on every page/,
    });
    await userEvent.click(row);
    expect(details()).toHaveTextContent("✓ /books (screen 'books')");
    expect(details()).toHaveTextContent(
      "note: /a (screen 'a') has other links",
    );
    expect(details().querySelector("script")).toBeNull();
  });

  it("says when the implementer stopped and shows load errors with Retry", async () => {
    reports.gates = { passed: false, results: [], stopped: "max_turns" };
    stored = [step("gates", "failed")];
    await showLive();
    expect(
      await within(details()).findByText(/stopped early \(max turns\)/),
    ).toBeInTheDocument();
  });

  it.each([undefined, { passed: false, results: [], stopped: "no version" }])(
    "says when the agent never started (report %j)",
    async (report) => {
      if (report) {
        reports.gates = report;
      }
      const base = GET.getMockImplementation();
      const [attempt] = RUN.attempts;
      GET.mockImplementation((path, init) =>
        path === "/api/projects/{name}/runs/{run_id}"
          ? ok({ ...RUN, attempts: [{ ...attempt, never_started: true }] })
          : base?.(path, init),
      );
      await showLive();
      expect(
        await within(details()).findByText(/The agent never started/),
      ).toBeInTheDocument();
      expect(within(details()).queryByText(/stopped early/)).toBeNull();
    },
  );

  it("shows an error with Retry", async () => {
    stored = [step("gates", "failed")];
    const base = GET.getMockImplementation();
    GET.mockImplementation((path, init) =>
      path.endsWith("/gates") ? apiError(500, "internal") : base?.(path, init),
    );
    await showLive();
    expect(
      await within(details()).findByText(/Couldn't load the gates/),
    ).toBeInTheDocument();
    GET.mockImplementation(base ?? (() => undefined));
    reports.gates = GATES;
    await userEvent.click(
      within(details()).getByRole("button", { name: "Retry" }),
    );
    expect(await within(details()).findByText("Failed")).toBeInTheDocument();
  });
});

describe("Review panel", () => {
  it("says before and while reviewing, then each verdict and item", async () => {
    stored = [step("gates", "passed")];
    await showLive();
    await tab(/Review/);
    expect(
      await within(details()).findByText(
        "The reviewer checks the diff after the gates pass.",
      ),
    ).toBeInTheDocument();
    await emit(step("review", "running"));
    expect(within(details()).getByText("Reviewing…")).toBeInTheDocument();

    reports.review = REVIEW("changes_requested");
    await emit(step("review", "failed"));
    expect(
      await within(details()).findByText("Changes requested"),
    ).toBeInTheDocument();
    expect(within(details()).getByText("· 1 of 3 met")).toBeInTheDocument();
    const items = [
      ...within(details()).getByRole("list", { name: "Done when" }).children,
    ];
    expect(items[0]).toHaveTextContent("Met: Migrations run");
    expect(items[0]).toHaveTextContent("db/migrate.py · 12-40");
    // A gate-checked item names the gate and the case that proved it (T99).
    expect(items[0]).toHaveTextContent(
      'checked by the gates: acceptance passed, case "Migrations apply cleanly"',
    );
    expect(items[1]).toHaveTextContent("Not met: Rollback works");
    // A partly covered item says what the gate proved and is still not a pass (T100).
    expect(items[2]).toHaveTextContent("Not checked: It is fast");
    expect(items[2]).toHaveTextContent(
      'partly checked by the gates: acceptance passed, case "Timing", proving 1 of 2 assertions',
    );
    expect(details().querySelector("script")).toBeNull();
    expect(details().querySelector('a[href^="javascript"]')).toBeNull();
  });

  it("shows the rule, a downgrade, the scope findings and what was ignored", async () => {
    reports.review = REVIEW("changes_requested");
    stored = [step("review", "failed")];
    await showLive();
    await tab(/Review/);
    const panel = within(details());
    expect(
      await panel.findByText(
        "Computed by SpoolHQ from the results below: item 2 is not met; item 3 could not be checked.",
      ),
    ).toBeInTheDocument();
    const fast = panel.getByRole("list", { name: "Done when" }).children[2];
    expect(fast).toHaveTextContent("Not checked: It is fast");
    expect(fast).toHaveTextContent(
      "Downgraded: the reviewer said met, but it named no file.",
    );
    const scope = panel.getByRole("list", {
      name: "Outside the ticket's scope",
    });
    expect(scope).toHaveTextContent("backend/api.py");
    expect(
      panel.getByRole("list", { name: "Ignored in the reviewer's answer" }),
    ).toHaveTextContent("the reviewer stated a verdict (approve)");
    expect(details().querySelector("script")).toBeNull();
  });

  it("shows the problems with the rest of the product and what happened to them", async () => {
    const title = "Problems with the rest of the product";
    const problem = {
      kind: "duplicates" as const,
      file: "pages/home.tsx",
      location: "formatMm",
      against: { file: "shared/format.ts", location: "1-4" },
      problem: `A second formatMm. ${XSS}`,
      fix: "Import the shared one.",
      covered_by: null,
      weight: "main" as const,
    };
    const review = REVIEW("changes_requested");
    reports.review = {
      ...review,
      product_problems: [
        problem,
        { ...problem, kind: "contradicts", covered_by: "T12" },
        { ...problem, kind: "contradicts", replaces_decision: 1 },
      ],
    };
    stored = [step("review", "failed")];
    await showLive();
    await tab(/Review/);
    const list = await within(details()).findByRole("list", { name: title });
    const [back, left, replaced] = list.children;
    for (const text of [
      "Builds something again",
      "Sent back",
      "pages/home.tsx · formatMm",
      "shared/format.ts · 1-4",
      "A second formatMm.",
      "Import the shared one.",
    ]) {
      expect(back).toHaveTextContent(text);
    }
    expect(left).toHaveTextContent("Goes against a decision");
    expect(left).toHaveTextContent("Left for T12");
    expect(replaced).toHaveTextContent("Replaces decision 001");
    expect(replaced).not.toHaveTextContent("Sent back");
    expect(details().querySelector("script")).toBeNull();

    reports.review = { ...review, product_problems: [] };
    await emit(step("review", "failed"));
    expect(
      await within(details()).findByText("None were found."),
    ).toBeInTheDocument();

    reports.review = review; // from before T120
    await emit(step("review", "failed"));
    await waitFor(() => {
      expect(within(details()).queryByText(title)).toBeNull();
    });
  });

  it("shows follow-ups apart from the problems sent back, and counts them", async () => {
    const when = `Opens **it** while loading. ${XSS}`;
    const edge = {
      kind: "breaks" as const,
      file: "form.tsx",
      location: "Form",
      against: { file: "list.tsx", location: "12" },
      problem: "Misses the preset.",
      when,
      fix: "Wait for the query.",
      covered_by: null,
      weight: "edge" as const,
    };
    const review = REVIEW("approved");
    reports.review = { ...review, product_problems: [edge] };
    stored = [step("review", "passed")];
    await showLive();
    await tab(/Review/);
    const list = await within(details()).findByRole("list", {
      name: "Follow-ups",
    });
    expect(list.children).toHaveLength(1);
    expect(list).toHaveTextContent("Follow-up");
    expect(within(list).getByText(when)).toBeInTheDocument(); // plain text
    expect(details().querySelector("script")).toBeNull();
    expect(details()).toHaveTextContent(/of \d+ met · 1 follow-up/);
    const title = "Problems with the rest of the product";
    expect(within(details()).queryByText(title)).toBeNull();

    const main = { ...edge, weight: "main" as const };
    reports.review = { ...review, product_problems: [main, edge] };
    await emit(step("review", "passed"));
    const back = await within(details()).findByRole("list", { name: title });
    expect(back.children).toHaveLength(1);
    expect(back).toHaveTextContent("Sent back");
  });

  it("says when nothing is outside the scope, and when there are no items", async () => {
    const review: Schemas["ReviewReport"] = {
      ...REVIEW("approved"),
      rule: "every item is met and no change is outside the ticket's scope",
      scope_findings: [],
      ignored: [],
    };
    reports.review = review;
    stored = [step("review", "passed")];
    await showLive();
    await tab(/Review/);
    expect(
      await within(details()).findByText(
        "No change outside the ticket's scope was reported.",
      ),
    ).toBeInTheDocument();

    reports.review = { ...review, verdict: "needs_human", items: [] };
    await emit(step("review", "passed"));
    expect(
      await within(details()).findByText(
        "This review has no results per “Done when” item.",
      ),
    ).toBeInTheDocument();
    expect(
      within(details()).queryByText(
        "No change outside the ticket's scope was reported.",
      ),
    ).toBeNull();
  });

  it.each([
    ["approved", "Approved"],
    ["needs_human", "Needs a person"],
  ] as const)("shows %s as icon and label", async (verdict, label) => {
    reports.review = REVIEW(verdict);
    stored = [step("review", "passed")];
    await showLive();
    await tab(/Review/);
    expect(await within(details()).findByText(label)).toBeInTheDocument();
  });
});

describe("Diff panel", () => {
  it("lists the files with totals and shows the selected file's diff", async () => {
    stored = [step("implement", "running")];
    await showLive();
    await tab(/Diff/);
    expect(
      await within(details()).findByText(
        "The diff appears once the agent has changed files.",
      ),
    ).toBeInTheDocument();

    reports.diff = DIFF;
    await emit(ev("run.phase", { phase: "commit", text: "commit" }));
    await within(details()).findByRole("list", { name: "Changed files" });
    expect(within(details()).getAllByText("4 files")).toHaveLength(2); // tab and totals
    const files = within(details()).getByRole("list", {
      name: "Changed files",
    });
    expect(
      within(files).getByText("src/old_name.py → src/new_name.py"),
    ).toBeInTheDocument();
    const view = within(details()).getByRole("region", {
      name: "Diff of src/app.py",
    });
    const lines = view.querySelectorAll("[data-kind]");
    expect([...lines].map((l) => l.getAttribute("data-kind"))).toEqual([
      "hunk",
      "context",
      "del",
      "add",
      "add",
    ]);
    expect(lines[3]).toHaveTextContent(/^2\+new one$/); // no old number, new line 2
    expect(lines[2]).toHaveTextContent(/^2−/); // old line 2, removed
    expect(view.querySelector("script, a")).toBeNull();

    await userEvent.click(within(files).getByRole("button", { name: /logo/ }));
    expect(
      within(details()).getByText("Binary file, not shown."),
    ).toBeInTheDocument();
    await userEvent.click(within(files).getByRole("button", { name: /big/ }));
    expect(
      within(details()).getByText("Diff cut at 2,000 lines."),
    ).toBeInTheDocument();
  });
});

describe("Transcript mini diff", () => {
  it("expands a file edit to its lines and opens it in the Diff tab", async () => {
    reports.diff = DIFF;
    stored = [
      ev("agent.file_edit", { path: "big.py", added: 80, removed: 0 }),
      ev("run.phase", { phase: "commit", text: "commit" }),
    ];
    await showLive();
    const log = await screen.findByRole("log", { name: "Transcript" });
    const row = within(log).getByRole("button", { name: /big\.py/ });
    expect(row).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(row);
    expect(within(log).getByText("Showing 50 of 81 lines")).toBeInTheDocument();
    expect(log.querySelectorAll("[data-kind]")).toHaveLength(50);

    await userEvent.click(
      within(log).getByRole("button", { name: "Open in Diff" }),
    );
    expect(
      within(details()).getByRole("tab", { name: /Diff/ }),
    ).toHaveAttribute("aria-selected", "true");
    expect(
      within(details()).getByRole("button", { name: /big\.py/ }),
    ).toHaveAttribute("aria-pressed", "true");
  });
});

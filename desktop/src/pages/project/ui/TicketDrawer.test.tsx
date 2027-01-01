import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ProjectDetail } from "@/entities/project";
import type { Ticket } from "@/entities/ticket";
import {
  api,
  DaemonError,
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
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });

const T01: Ticket = {
  id: "T01",
  unblock_queued: false,
  file_name: "T01-repo.md",
  meta: {
    id: "T01",
    title: "Repository and tooling",
    phase: 0,
    depends_on: [],
    status: "done",
    estimate_h: 1.5,
    review_required: false,
    unanchored_criteria: false,
    ui_shell: false,
  },
  body: "## Scope\n\n- CI on three systems\n\n## Done when\n\n- [ ] CI is green\n",
  done_when: [{ text: "CI is green", checked: false, check: null }],
  activity: null,
};

const T04: Ticket = {
  id: "T04",
  unblock_queued: false,
  file_name: "T04-db.md",
  meta: {
    id: "T04",
    title: "Database layer",
    phase: 1,
    depends_on: ["T01"],
    status: "blocked",
    estimate_h: 2,
    review_required: true,
    unanchored_criteria: false,
    ui_shell: false,
  },
  body: [
    "## Purpose",
    "Store results.",
    "",
    "## Scope",
    "- [x] tables",
    "- <script>window.pwned = true</script>",
    "",
    "## Done when",
    "- [ ] Migrations run",
    "  on a fresh database",
    "- [ ] Rollback works <!-- check: diff -->",
    "- [ ] `just test` passes <!-- check: gate:test -->",
    "",
  ].join("\n"),
  done_when: [
    {
      text: "Migrations run\n  on a fresh database",
      checked: false,
      check: null,
    },
    { text: "Rollback works", checked: false, check: "diff" },
    { text: "`just test` passes", checked: false, check: "gate:test" },
  ],
  activity: {
    attempts: 2,
    tokens: 10,
    cost_micro_usd: null,
    run_id: 7,
    reason: "gates failed",
    marks: [],
  },
};

const T05: Ticket = {
  ...T01,
  id: "T05",
  unblock_queued: false,
  file_name: "T05-api.md",
  meta: {
    ...T01.meta,
    id: "T05",
    title: "API",
    status: "ready",
    depends_on: ["T04"],
  },
};

const DETAIL: ProjectDetail = {
  name: "demo",
  done: 1,
  total: 3,
  run_state: "idle",
  needs_you: 1,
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
  next_ticket: null,
  idle: null,
};

const T04_RUN = {
  id: 7,
  kind: "ticket",
  ticket_id: "T04",
  status: "blocked",
  reason: "gates failed after 2 retries",
  started_at: "2026-11-06T10:00:00Z",
  ended_at: null,
  reset_at: null,
  progress_note: null,
};
const T04_ATTEMPT = {
  number: 2,
  run_id: 7,
  kind: "gate_retry",
  status: "gates_failed",
  backend: "claude-code-cli",
  model: null,
  input_tokens: 1000,
  output_tokens: 500,
  cost_micro_usd: null,
  started_at: "2026-11-06T10:00:00Z",
  ended_at: "2026-11-06T10:22:05Z",
};

const detailOf = (ticket: Ticket) => ({
  ...ticket,
  run: ticket.id === "T04" ? T04_RUN : null,
  attempts: ticket.id === "T04" ? [T04_ATTEMPT] : [],
  // As the daemon judges T04: its second item was corrected by the resolver.
  judged: ticket.done_when.map(({ text, check }, index) => ({
    text,
    check,
    before: index === 1 ? "Rollback works in <b>one</b> step" : null,
    result:
      ticket.id === "T04" ? (["met", "not_met", null][index] ?? null) : null,
    reason: index === 1 ? "no down step" : null,
  })),
  history: [],
  history_hidden: 0,
  git: {
    branch: null,
    commits: null,
    diff_lines: null,
    commit: null,
    commit_url: null,
    tag: null,
    pr_number: null,
    pr_url: null,
    pr_state: null,
    pr_checked_at: null,
  },
});

const notFound = () =>
  Promise.reject(
    new DaemonError({
      kind: "api",
      status: 404,
      code: "not_found",
      message: "no review",
      field: null,
      etag: null,
      current: null,
    }),
  );

function show(path: string) {
  const router = createMemoryRouter(
    [{ path: "/p/:id", element: <ProjectPage /> }],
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
  return router;
}

const drawer = () => screen.queryByRole("complementary");

describe("ticket drawer", () => {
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
    GET.mockImplementation((path, init) => {
      switch (path) {
        case "/api/projects/{name}":
          return ok(DETAIL);
        case "/api/projects/{name}/spec":
          return ok({ content: "# Objective" });
        case "/api/projects/{name}/runs/current":
          return ok({ active: false, run: null, phases: [], attempts: 0 });
        case "/api/projects/{name}/tickets":
          return ok({ tickets: [T01, T04, T05], invalid: [] });
        case "/api/projects/{name}/features":
          return ok({ features: [], invalid: [] });
        case "/api/projects/{name}/plan":
          return ok({
            state: "approved",
            generated_at: null,
            ticket_count: 3,
            total_h: 5.5,
            problems: [],
            warnings: [],
            missing_inputs: [],
            not_built: [],
            understood: [],
          });
        case "/api/projects/{name}/runs/{run_id}":
          return ok({
            ...T04_RUN,
            ended_at: "2026-11-06T11:00:00Z",
            attempts: [2, 3, 4].map((number) => ({ ...T04_ATTEMPT, number })),
          });
        case "/api/projects/{name}/runs/{run_id}/events":
          return ok({
            items: [
              {
                seq: 1,
                run_id: 7,
                attempt: 2,
                ticket: "T04",
                type: "agent.message",
                ts: "2026-11-06T10:01:00Z",
                data: { text: "what attempt 2 said" },
              },
            ],
            next_after: null,
            total: 1,
          });
        case "/api/projects/{name}/runs/{run_id}/attempts/{number}/gates":
        case "/api/projects/{name}/runs/{run_id}/attempts/{number}/diff":
          return notFound();
        case "/api/projects/{name}/settings":
          return ok({ settings: { limits: {} } });
        case "/api/projects/{name}/runs":
          return ok({ items: [], next_cursor: null });
        case "/api/projects/{name}/runs/{run_id}/attempts/{number}/review": {
          const { number } = (init as { params: { path: { number: number } } })
            .params.path;
          // The newest attempt stopped before review; the one before has items.
          return number === 4
            ? notFound()
            : ok({
                verdict: "changes_requested",
                rule: "",
                scope_findings: [],
                ignored: [],
                summary: "",
                stopped: null,
                items: [
                  {
                    text: "Migrations run\n  on a fresh database",
                    result: "met",
                    reason: "ok",
                    evidence: [],
                    downgraded: null,
                  },
                  {
                    text: "Rollback works",
                    result: "not_met",
                    reason: "no down step",
                    evidence: [],
                    downgraded: null,
                  },
                ],
              });
        }
        case "/api/projects/{name}/tickets/{ticket_id}": {
          const { ticket_id } = (
            init as { params: { path: { ticket_id: string } } }
          ).params.path;
          const ticket = [T01, T04, T05].find((t) => t.id === ticket_id);
          return ticket ? ok(detailOf(ticket)) : notFound();
        }
        case "/api/agents":
          return ok({
            backends: [],
            graphify: { state: "unavailable", version: null, size: null },
          });
        case "/api/settings":
          return ok({ secrets: {} });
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

  it("opens from a row click with ?ticket=, and Esc closes it", async () => {
    const router = show("/p/demo?tab=tickets");
    await userEvent.click(await screen.findByText("Database layer"));

    expect(router.state.location.search).toBe("?tab=tickets&ticket=T04");
    const aside = within(drawer() as HTMLElement);
    expect(
      aside.getByRole("heading", { name: "Database layer" }),
    ).toBeVisible();
    expect(aside.getByText("Blocked")).toBeInTheDocument();
    expect(
      await aside.findByRole("button", { name: "Unblock" }),
    ).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    expect(drawer()).toBeNull();
    expect(router.state.location.search).toBe("?tab=tickets");
  });

  it("opens from a problem link", async () => {
    GET.mockImplementation(
      ((original) => (path: string, init?: unknown) =>
        path === "/api/projects/{name}/plan"
          ? ok({
              state: "draft",
              generated_at: null,
              feature: null,
              ticket_count: 1,
              total_h: 2,
              problems: [
                {
                  code: "missing_done_when",
                  message: "T05 has no 'Done when'",
                  ticket_ids: ["T05"],
                },
              ],
              warnings: [],
              missing_inputs: [],
              not_built: [],
              understood: [],
            })
          : original(path, init))(GET.getMockImplementation() as Handler),
    );
    const router = show("/p/demo?tab=tickets");
    await userEvent.click(
      await screen.findByRole("button", { name: "T05 has no 'Done when'" }),
    );
    expect(router.state.location.search).toBe("?tab=tickets&ticket=T05");
    expect(
      within(drawer() as HTMLElement).getByRole("heading", { name: "API" }),
    ).toBeInTheDocument();
  });

  it("is restored from the URL on reload, with its sections", async () => {
    show("/p/demo?tab=tickets&ticket=T04");
    const aside = within(
      await screen.findByRole("complementary", { name: "Ticket T04" }),
    );
    expect(
      await aside.findByRole("heading", { name: "Database layer" }),
    ).toBeInTheDocument();
    // Scope: markdown without the Done-when section; raw HTML stays inert.
    const scope = within(aside.getByRole("region", { name: "Scope" }));
    expect(scope.getByText("Store results.")).toBeInTheDocument();
    expect(scope.getByRole("checkbox")).toBeDisabled();
    expect(scope.queryByText("Migrations run")).toBeNull();
    expect(document.querySelector("script")).toBeNull();

    const done = aside.getByRole("region", { name: "Done when" });
    const items = await waitFor(() => {
      const found = [...done.querySelectorAll("li")].map((li) =>
        li.getAttribute("data-review"),
      );
      expect(found).toEqual(["met", "not_met", "none"]);
      return found;
    });
    expect(items).toHaveLength(3);
    // An item that wraps shows whole, and its verdict is still found.
    expect(
      within(done).getByText("Migrations run on a fresh database"),
    ).toBeInTheDocument();
    expect(within(done).getByText("Not reviewed yet")).toBeInTheDocument();
    expect(within(done).getByText("no down step")).toBeInTheDocument();
    // The corrected text with its verdict, and the text before it as plain text.
    expect(
      within(done).getByText("Before: Rollback works in <b>one</b> step"),
    ).toBeInTheDocument();
    // Each item's check: the verdicts still match items with a marker.
    expect(within(done).getByText("Diff · not validated")).toBeInTheDocument();
    expect(within(done).getByText("Diff")).toBeInTheDocument();
    expect(within(done).getByText("Gate: test")).toBeInTheDocument();
    expect(within(done).queryByText(/<!--/)).toBeNull();

    const deps = within(aside.getByRole("region", { name: "Dependencies" }));
    expect(deps.getByRole("button", { name: "Open T01" })).toHaveAttribute(
      "data-met",
      "true",
    );
    expect(deps.getByRole("button", { name: "Open T05" })).toBeInTheDocument();
    const details = within(aside.getByRole("region", { name: "Details" }));
    expect(details.getByText("Yes")).toBeInTheDocument();
  });

  it("follows a dependency chip, and ✕ closes", async () => {
    const router = show("/p/demo?tab=tickets&ticket=T04");
    const aside = within(
      await screen.findByRole("complementary", { name: "Ticket T04" }),
    );
    const deps = within(
      await aside.findByRole("region", { name: "Dependencies" }),
    );
    await userEvent.click(deps.getByRole("button", { name: "Open T01" }));
    expect(router.state.location.search).toBe("?tab=tickets&ticket=T01");
    await userEvent.click(
      within(drawer() as HTMLElement).getByRole("button", { name: "Close" }),
    );
    expect(drawer()).toBeNull();
  });

  it("follows a Waits-for chip, and an attempt link opens that attempt's replay", async () => {
    const router = show("/p/demo?tab=tickets&ticket=T05");
    const aside = within(
      await screen.findByRole("complementary", { name: "Ticket T05" }),
    );
    // T05 waits for T04 (blocked): its action says so.
    expect(
      await aside.findByRole("button", { name: "Run this ticket" }),
    ).toBeDisabled();
    // The "Waits for" chip in the header (the Dependencies section has one too).
    await userEvent.click(
      aside.getAllByRole("button", { name: "Open T04" })[0] as HTMLElement,
    );
    expect(router.state.location.search).toBe("?tab=tickets&ticket=T04");
    const blocked = within(drawer() as HTMLElement);
    await userEvent.click(
      await blocked.findByRole("button", {
        name: "Open attempt 2 in the Run tab",
      }),
    );
    expect(router.state.location.search).toBe(
      "?tab=tickets&ticket=T04&run=7&attempt=2",
    );
    expect(screen.getByRole("tab", { name: /Run/ })).toHaveAttribute(
      "data-state",
      "active",
    );
    const banner = await screen.findByRole("region", { name: "Replay" });
    expect(
      within(banner).getByText(/^Run 7 · attempt 2 \(1 of 3 in this run\)/),
    ).toBeVisible();
    expect(await screen.findByText("what attempt 2 said")).toBeInTheDocument();
  });

  it("reopens the same replay from ?run=&attempt= on a reload, and leaves it", async () => {
    const router = show("/p/demo?tab=run&run=7&attempt=3");
    const banner = await screen.findByRole("region", { name: "Replay" });
    expect(
      within(banner).getByText(/^Run 7 · attempt 3 \(2 of 3 in this run\)/),
    ).toBeVisible();
    await userEvent.click(
      within(banner).getByRole("button", { name: "Next attempt" }),
    );
    expect(router.state.location.search).toBe("?tab=run&run=7&attempt=4");
    await userEvent.click(
      await screen.findByRole("button", { name: "Back to past runs" }),
    );
    expect(router.state.location.search).toBe("?tab=run");
    expect(screen.queryByRole("region", { name: "Replay" })).toBeNull();
  });

  it("says when the ticket no longer exists", async () => {
    const router = show("/p/demo?tab=tickets&ticket=T99");
    expect(
      await screen.findByText("This ticket no longer exists."),
    ).toBeInTheDocument();
    const aside = within(drawer() as HTMLElement);
    await userEvent.click(
      aside.getAllByRole("button", { name: "Close" }).at(-1) as HTMLElement,
    );
    expect(drawer()).toBeNull();
    expect(router.state.location.search).toBe("?tab=tickets");
  });

  describe("Add ticket", () => {
    const POST = vi.mocked(api.POST) as unknown as ReturnType<
      typeof vi.fn<Handler>
    >;
    const T06: Ticket = {
      ...T05,
      id: "T06",
      unblock_queued: false,
      file_name: "T06-new-thing.md",
      meta: { ...T05.meta, id: "T06", title: "New thing", depends_on: ["T01"] },
    };
    let saved: boolean;
    const newDrawer = () =>
      within(screen.getByRole("complementary", { name: "New ticket" }));
    const open = async () => {
      const router = show("/p/demo?tab=tickets");
      await userEvent.click(
        await screen.findByRole("button", { name: "Add ticket" }),
      );
      expect(router.state.location.search).toBe("?tab=tickets&ticket=new");
      return router;
    };

    beforeEach(() => {
      saved = false;
      const base = GET.getMockImplementation() as Handler;
      GET.mockImplementation((path, init) => {
        if (saved && path === "/api/projects/{name}/tickets") {
          return ok({ tickets: [T01, T04, T05, T06], invalid: [] });
        }
        const id = (init as { params?: { path?: { ticket_id?: string } } })
          .params?.path?.ticket_id;
        return saved && id === "T06" ? ok(detailOf(T06)) : base(path, init);
      });
      POST.mockImplementation(() => {
        saved = true;
        return ok(T06);
      });
    });

    it("opens an empty form, and Save shows the new id and its row", async () => {
      const router = await open();
      const form = newDrawer();
      expect(form.getByRole("heading", { name: "New ticket" })).toBeVisible();
      expect(form.getByText("Assigned on save")).toBeVisible();
      expect(form.getByRole("textbox", { name: "Title" })).toHaveValue("");
      expect(form.getByRole("textbox", { name: "Scope" })).toHaveValue("");
      expect(form.getByRole("textbox", { name: "Done when" })).toHaveValue("");
      expect(form.queryByRole("alert")).toBeNull(); // no errors before typing
      const save = form.getByRole("button", { name: "Save" });
      expect(save).toBeDisabled();
      expect(save).toHaveAccessibleDescription("Give the ticket a title first");

      await userEvent.type(
        form.getByRole("textbox", { name: "Title" }),
        "New thing",
      );
      await userEvent.type(
        form.getByRole("textbox", { name: "Done when" }),
        "- [[ ] It works",
      );
      await userEvent.click(form.getByRole("checkbox", { name: /T01/ }));
      // Enabled now; the disabled one was another element (ReasonButton).
      await userEvent.click(form.getByRole("button", { name: "Save" }));
      expect(POST).toHaveBeenCalledWith("/api/projects/{name}/tickets", {
        params: { path: { name: "demo" } },
        body: {
          title: "New thing",
          scope: "",
          done_when: "- [ ] It works",
          depends_on: ["T01"],
          estimate_h: 1,
          review_required: false,
          ui_shell: false,
        },
      });
      await waitFor(() => {
        expect(router.state.location.search).toBe("?tab=tickets&ticket=T06");
      });
      const aside = within(
        await screen.findByRole("complementary", { name: "Ticket T06" }),
      );
      expect(
        await aside.findByRole("heading", { name: "New thing" }),
      ).toBeVisible();
      expect(
        document.querySelector('tr[data-ticket="T06"]'),
      ).toBeInTheDocument();
    });

    it("Cancel closes an untouched form, and asks first once there is text", async () => {
      const router = await open();
      await userEvent.click(
        newDrawer().getByRole("button", { name: "Cancel" }),
      );
      expect(drawer()).toBeNull();
      expect(router.state.location.search).toBe("?tab=tickets");

      await userEvent.click(screen.getByRole("button", { name: "Add ticket" }));
      await userEvent.type(
        newDrawer().getByRole("textbox", { name: "Scope" }),
        "half an idea",
      );
      await userEvent.click(
        newDrawer().getByRole("button", { name: "Cancel" }),
      );
      const confirm = within(
        screen.getByRole("dialog", { name: "Discard the new ticket?" }),
      );
      await userEvent.click(
        confirm.getByRole("button", { name: "Keep going" }),
      );
      expect(newDrawer().getByRole("textbox", { name: "Scope" })).toHaveValue(
        "half an idea",
      );
      await userEvent.click(
        newDrawer().getByRole("button", { name: "Cancel" }),
      );
      await userEvent.click(
        screen.getByRole("button", { name: "Discard changes" }),
      );
      expect(drawer()).toBeNull();
      expect(POST).not.toHaveBeenCalled();
    });

    it("shows a 422 next to its field and keeps the form", async () => {
      POST.mockImplementation(() =>
        Promise.reject(
          new DaemonError({
            kind: "api",
            status: 422,
            code: "validation_error",
            message: "“Done when” needs at least one checklist item",
            field: "done_when",
            etag: null,
            current: null,
          }),
        ),
      );
      await open();
      const form = newDrawer();
      await userEvent.type(form.getByRole("textbox", { name: "Title" }), "X");
      await userEvent.click(form.getByRole("button", { name: "Save" }));
      const field = form.getByRole("textbox", { name: "Done when" });
      await waitFor(() => {
        expect(field).toHaveAccessibleDescription(
          /“Done when” needs at least one checklist item/,
        );
      });
      expect(field).toBeInvalid();
      expect(form.getByRole("textbox", { name: "Title" })).toHaveValue("X");
    });
  });
});

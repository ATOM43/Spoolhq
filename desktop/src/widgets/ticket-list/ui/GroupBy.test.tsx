import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ProjectDetail } from "@/entities/project";
import type { Ticket, TicketStatus } from "@/entities/ticket";
import { api, type Schemas } from "@/shared/api";

import { featureGroups, groupTickets } from "../model/groups";
import { TicketList } from "./TicketList";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn() } };
});

type Handler = (path: string) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });
const user = userEvent;

const ticket = (
  id: string,
  feature: string | null,
  status: TicketStatus,
  phase = 0,
): Ticket => ({
  id,
  unblock_queued: false,
  file_name: `${id}-x.md`,
  meta: {
    id,
    title: `Title ${id}`,
    phase,
    depends_on: [],
    status,
    estimate_h: 2,
    review_required: false,
    unanchored_criteria: false,
    ui_shell: false,
    feature,
  },
  body: "",
  done_when: [],
  activity: null,
});

const brief = (
  id: string,
  state: Schemas["FeatureView"]["state"] = "open",
  title = `Title of ${id}`,
): Schemas["FeatureView"] => ({
  id,
  kind: id.startsWith("B") ? "bug" : "feature",
  title,
  created: "2026-12-30",
  state,
  approved: true,
  tickets: ["T01"],
});

const TICKETS = [
  ticket("T01", "F01", "done"),
  ticket("T02", "F01", "done"),
  ticket("T03", "F02", "done"),
  ticket("T04", "F02", "ready", 1),
  ticket("T05", null, "done"),
  ticket("T06", "F02", "blocked"),
  ticket("T07", null, "running"),
  ticket("T08", "F02", "done", 1),
  ticket("T09", "F03", "draft"),
  ticket("T10", "F02", "ready"),
  ticket("T11", "F02", "awaiting_approval"),
];
const FEATURES = [brief("F01", "done"), brief("F02"), brief("F03", "draft")];

let tickets: Ticket[];
let features: () => unknown;
const onOpen = vi.fn<(id: string) => void>();
const onOpenBrief = vi.fn<(id: string) => void>();

function show(name = "demo") {
  const project: ProjectDetail = {
    name,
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
    first_plan: false,
    next_ticket: null,
    idle: null,
  };
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TicketList
        project={project}
        onOpen={onOpen}
        onAdd={vi.fn()}
        onNewWork={vi.fn()}
        onOpenBrief={onOpenBrief}
        blockerFor={() => null}
        onOpenSpec={vi.fn()}
        onOpenUiSpec={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

const choice = () => screen.findByRole("combobox", { name: "Group by" });
const byFeature = async () => {
  await waitFor(async () => {
    expect(await choice()).toBeEnabled();
  });
  await user.selectOptions(await choice(), "Feature");
};
const showDone = () =>
  user.click(screen.getByRole("checkbox", { name: "Show done" }));
/** Each group's name and the tickets it shows. */
const list = () =>
  [...document.querySelectorAll("tbody")].map((group) =>
    [
      group.getAttribute("aria-label"),
      ...[...group.querySelectorAll("tr[data-ticket]")].map((row) =>
        row.getAttribute("data-ticket"),
      ),
    ].join(" "),
  );
const head = (name: string) =>
  document.querySelector(`tbody[aria-label="${name}"] th`)?.textContent;
const toggle = (id: string) =>
  screen.getByRole("button", { name: `Tickets of ${id}` });
const STATUS = [
  "Draft T09",
  "Needs approval T11",
  "Blocked T06",
  "Running T07",
  "Ready T04 T10",
  "Done",
];
const FEATURE = [
  "F03 T09",
  "F02 T11 T06 T04 T10",
  "F01",
  "Without a feature T07",
];

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  tickets = TICKETS;
  features = () => ok({ features: FEATURES, invalid: [] });
  GET.mockImplementation((path) => {
    switch (path) {
      case "/api/projects/{name}/tickets":
        return ok({ tickets, invalid: [] });
      case "/api/projects/{name}/plan":
        return ok({ state: "approved", problems: [], run: null });
      case "/api/projects/{name}/features":
        return features();
      case "/api/projects/{name}/follow-ups":
        return ok({ items: [] });
      case "/api/projects/{name}/runs/current":
        return ok({ active: false, run: null, phases: [] });
    }
    return new Promise(() => undefined);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("grouping the tickets", () => {
  it("is by status at first, and by feature when chosen", async () => {
    show();
    expect(await choice()).toHaveValue("status");
    expect(list()).toEqual(STATUS);
    await byFeature();
    expect(list()).toEqual(FEATURE);
    expect(head("F02")).toBe("F02Title of F02In progress2 of 6 done");
    expect(head("F01")).toBe("F01Title of F01Done2 of 2 done");
    expect(head("Without a feature")).toBe("Without a feature1 of 2 done");
    // The id is in the group's line and not in the rows again.
    expect(screen.getAllByText("F02")).toHaveLength(1);
  });

  it("has every ticket in exactly one group, in both", () => {
    const all = TICKETS.map((t) => t.id);
    for (const groups of [
      groupTickets(TICKETS),
      featureGroups(TICKETS, { features: FEATURES, invalid: [] }),
      featureGroups(TICKETS, { features: [], invalid: [] }),
    ]) {
      const ids = groups.flatMap((group) => group.tickets.map((t) => t.id));
      expect(ids.sort()).toEqual(all);
    }
  });

  it("puts the newest feature first by number, and those without one last", () => {
    const ids = ["F09", null, "F10", "F100", "F02"];
    const own = ids.map((id, n) => ticket(`T0${String(n)}`, id, "ready"));
    const found = featureGroups(own, { features: [], invalid: [] });
    expect(found.map((g) => g.id)).toEqual(["F100", "F10", "F09", "F02", null]);
  });

  it("has the bugs after the features, the newest first in each", async () => {
    const ids = ["B02", "F01", null, "B10", "F02"];
    tickets = ids.map((id, n) => ticket(`T0${String(n)}`, id, "ready"));
    tickets.push(ticket("T09", "B03", "done"));
    features = () =>
      ok({
        features: [
          ...FEATURES,
          brief("B02"),
          brief("B10"),
          brief("B03", "done"),
        ],
        invalid: [],
      });
    show();
    await waitFor(async () => {
      expect(await choice()).toBeEnabled();
    });
    await user.selectOptions(await choice(), "Feature or bug");
    expect(list()).toEqual([
      "F02 T04",
      "F01 T01",
      "B10 T03",
      "B03",
      "B02 T00",
      "Without a feature or bug T02",
    ]);
    expect(head("B03")).toBe("B03Title of B03Fixed1 of 1 done");
    const icons = (id: string) =>
      screen
        .getByRole("button", { name: `Open the brief of ${id}` })
        .querySelectorAll("svg").length;
    expect([icons("B02"), icons("F02")]).toEqual([1, 0]);
  });

  it("offers no choice without a feature that has tickets", async () => {
    localStorage.setItem("spoolhq.tickets.group-by.demo", "feature");
    tickets = [ticket("T01", null, "ready"), ticket("T02", null, "done")];
    show();
    await screen.findByText("Title T01");
    expect(screen.queryByRole("combobox", { name: "Group by" })).toBeNull();
    expect(list()).toEqual(["Ready T01", "Done"]);
  });

  it("names a brief that can't be read and one that is gone", async () => {
    tickets = [ticket("T01", "F01", "ready"), ticket("T02", "F02", "ready")];
    features = () =>
      ok({
        features: [],
        invalid: [
          { id: "F01", file_name: "F01-x.md", errors: ["no title"] },
          { id: "F02", file_name: null, errors: ["gone"] },
        ],
      });
    show();
    await byFeature();
    expect(head("F01")).toBe("F01The brief can't be read0 of 1 done");
    expect(head("F02")).toBe("F02The brief is gone0 of 1 done");
    await user.click(
      screen.getByRole("button", { name: "Open the brief of F01" }),
    );
    expect(onOpenBrief.mock.calls).toEqual([["F01"]]);
    // There is nothing to open.
    expect(
      screen.queryByRole("button", { name: "Open the brief of F02" }),
    ).toBeNull();
  });

  it("hides the done tickets, and a group of only done ones stays as a closed line", async () => {
    show();
    await byFeature();
    expect(toggle("F01")).toHaveAttribute("aria-expanded", "false");
    await showDone();
    expect(list()).toEqual([
      "F03 T09",
      "F02 T11 T06 T04 T10 T03 T08",
      "F01",
      "Without a feature T07 T05",
    ]);
    await user.click(toggle("F01"));
    expect(list()[2]).toBe("F01 T01 T02");
    await showDone();
    expect(list()).toEqual(FEATURE);
  });

  it("opens a group of hidden tickets by showing the done ones", async () => {
    show();
    await byFeature();
    await user.click(toggle("F01"));
    expect(list()[2]).toBe("F01 T01 T02");
    expect(screen.getByRole("checkbox", { name: "Show done" })).toBeChecked();
  });

  it("counts all tickets of a feature also with a search and a phase", async () => {
    show();
    await byFeature();
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Phase" }),
      "1",
    );
    expect(list()).toEqual(["F02 T04"]);
    expect(head("F02")).toContain("2 of 6 done");
    await user.type(screen.getByRole("searchbox"), "T08");
    expect(list()).toEqual(["F02"]); // its one match is done and hidden
    await showDone();
    expect(list()).toEqual(["F02 T08"]);
    expect(head("F02")).toContain("2 of 6 done");
    await user.selectOptions(await choice(), "Status");
    expect(list()).toEqual(["Done T08"]);
    await user.type(screen.getByRole("searchbox"), "x");
    expect(screen.getByText("No tickets match.")).toBeVisible();
  });

  it("lets a title of 80 characters without a space break", async () => {
    const long = "x".repeat(80);
    const own = ticket("T01", "F01", "ready");
    tickets = [{ ...own, meta: { ...own.meta, title: long } }];
    features = () =>
      ok({ features: [brief("F01", "open", long)], invalid: [] });
    show();
    await byFeature();
    const shown = screen.getAllByText(long);
    expect(shown).toHaveLength(2); // the feature's and the ticket's
    for (const title of shown) {
      expect(title).toHaveClass("wrap-anywhere");
    }
  });

  it("works with the keyboard", async () => {
    show();
    await byFeature();
    (await choice()).focus();
    await user.tab(); // Show done
    await user.tab(); // Add ticket
    await user.tab(); // New work
    await user.tab();
    expect(toggle("F03")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(list()[0]).toBe("F03");
    await user.keyboard(" ");
    expect(list()[0]).toBe("F03 T09");
    await user.tab();
    await user.keyboard("{Enter}");
    expect(onOpenBrief.mock.calls).toEqual([["F03"]]);
    expect(list()[0]).toBe("F03 T09");
  });
});

describe("the remembered grouping", () => {
  const again = async (name?: string) => {
    cleanup();
    show(name);
    await waitFor(async () => {
      expect(await choice()).toBeEnabled();
    });
  };

  it("is there after a reload, for its own project", async () => {
    show("one");
    await byFeature();
    await again("two");
    expect(await choice()).toHaveValue("status");
    await again("one");
    expect(await choice()).toHaveValue("feature");
    expect(list()).toEqual(FEATURE);
    await user.selectOptions(await choice(), "Status");
    await again("one");
    expect(list()).toEqual(STATUS);
  });

  it("counts a value that isn't known as Status", async () => {
    localStorage.setItem("spoolhq.tickets.group-by.demo", "constructor");
    await again();
    expect(await choice()).toHaveValue("status");
  });

  it("still groups when the storage throws", async () => {
    const fail = () => {
      throw new DOMException("denied", "SecurityError");
    };
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(fail);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(fail);
    show();
    await byFeature();
    expect(list()).toEqual(FEATURE);
  });

  it.each([
    [
      "load",
      () => new Promise(() => undefined),
      "Loading the features…",
    ] as const,
    [
      "can't be loaded",
      () => Promise.reject(new Error("no answer")),
      "The features couldn't be loaded",
    ] as const,
  ])("waits by status while the features %s", async (_, answer, reason) => {
    localStorage.setItem("spoolhq.tickets.group-by.demo", "feature");
    features = answer;
    show();
    await waitFor(async () => {
      expect(await choice()).toHaveAccessibleDescription(reason);
    });
    expect(await choice()).toBeDisabled();
    expect(await choice()).toHaveValue("status");
    expect(list()).toEqual(STATUS);
    expect(localStorage.getItem("spoolhq.tickets.group-by.demo")).toBe(
      "feature",
    );
  });
});

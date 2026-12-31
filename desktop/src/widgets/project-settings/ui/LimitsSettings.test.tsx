import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, DaemonError } from "@/shared/api";

import { ProjectSettings } from "./ProjectSettings";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), PUT: vi.fn() } };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const PUT = vi.mocked(api.PUT) as unknown as ReturnType<typeof vi.fn<Handler>>;

const GATES = "Retries after failed checks";
const REVIEWS = "Retries after a review";
const MOST = "Most reviews per ticket";
const RESOLVER = "Resolver actions per ticket";
const DEFAULTS =
  "3 retries after failed checks · 2 after a review · 4 reviews · 2 resolver actions";
const NEXT_START =
  /A run in progress uses this from its next start or resume\./;

const withEtag = (data: unknown) =>
  Promise.resolve({
    data,
    response: new Response(null, { headers: { ETag: '"e1"' } }),
  });

let settings: Record<string, unknown>;
let active: boolean;

async function show(open = true) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ProjectSettings project="demo" busy={null} onDirtyChange={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const heading = await screen.findByRole("heading", { name: "Limits" });
  if (open) {
    await userEvent.click(heading);
  }
}

const type = async (label: string, text: string) => {
  await userEvent.clear(screen.getByLabelText(label));
  await userEvent.type(screen.getByLabelText(label), text);
};
const save = () =>
  userEvent.click(screen.getByRole("button", { name: "Save" }));
const sent = () =>
  (PUT.mock.calls[0]?.[1] as { body: { settings: unknown } }).body.settings;

describe("Settings tab · Limits", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    settings = { name: "demo" };
    active = false;
    GET.mockImplementation((path) => {
      if (path === "/api/agents") {
        const ready = { installed: true, logged_in: true, reason: null };
        return Promise.resolve({
          data: {
            backends: [{ name: "claude-code-cli", ...ready }],
            graphify: { state: "unavailable", version: null, size: null },
          },
        });
      }
      if (path === "/api/projects/{name}/settings") {
        return withEtag({ settings });
      }
      if (path === "/api/projects/{name}/runs/current") {
        return Promise.resolve({ data: { active, run: null } });
      }
      throw new Error(`unexpected GET ${path}`);
    });
    PUT.mockImplementation((_path, init) =>
      withEtag({
        settings: (init as { body: { settings: unknown } }).body.settings,
      }),
    );
  });

  it("is closed at first, with the four numbers in its line", async () => {
    await show(false);
    expect(screen.getByText(DEFAULTS)).toBeVisible();
    expect(screen.getByLabelText(GATES)).not.toBeVisible();
    await userEvent.click(screen.getByText(DEFAULTS));
    expect(screen.getByLabelText(GATES)).toBeVisible();
    expect(screen.getByLabelText(REVIEWS)).toHaveAccessibleDescription(
      "A round that solved everything asked before is free",
    );
    expect(screen.queryByText(NEXT_START)).toBeNull();
  });

  it("reads the four values and saves only the one that changed", async () => {
    settings = {
      name: "demo",
      run: { unattended: true, resolve_blocks: true },
      limits: { gate_retries: 4, review_retries: 1, max_resolutions: 3 },
    };
    await show();
    expect(
      [GATES, REVIEWS, MOST, RESOLVER].map(
        (label) => screen.getByLabelText<HTMLInputElement>(label).value,
      ),
    ).toEqual(["4", "1", "4", "3"]);
    await type(MOST, "8");
    await save();
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledTimes(1);
    });
    expect(sent()).toEqual({
      ...settings,
      limits: {
        gate_retries: 4,
        review_retries: 1,
        max_resolutions: 3,
        max_reviews: 8,
      },
    });
  });

  it("resets to the defaults, saved like any other change", async () => {
    settings = { name: "demo", limits: { gate_retries: 9, max_reviews: 10 } };
    await show();
    await userEvent.click(
      screen.getByRole("button", { name: "Reset to defaults" }),
    );
    expect(screen.getByText(DEFAULTS)).toBeVisible();
    await save();
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledTimes(1);
    });
    expect(sent()).toEqual({
      name: "demo",
      limits: { gate_retries: 3, max_reviews: 4 },
    });
  });

  it("saves a token budget for the ticket and shows what the daemon refuses", async () => {
    await show();
    const field = screen.getByLabelText("Token budget per ticket");
    expect(field).toHaveAccessibleDescription(
      expect.stringContaining("subscriptions included"),
    );
    await userEvent.type(field, "3000000");
    await save();
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledTimes(1);
    });
    expect(sent()).toEqual({
      name: "demo",
      agents: { budget_per_ticket: { tokens: 3_000_000 } },
    });
  });

  it("shows the range of a number outside it", async () => {
    await show();
    await type(GATES, "11");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Must be a whole number from 0 to 10",
    );
    expect(screen.getByLabelText(GATES)).toBeInvalid();
  });

  it("opens to what the daemon refused", async () => {
    PUT.mockRejectedValue(
      new DaemonError({
        kind: "api",
        status: 422,
        code: "validation_error",
        message: "the daemon says no",
        field: "limits.max_reviews",
        etag: null,
        current: null,
      }),
    );
    await show();
    await type(MOST, "7");
    await userEvent.click(screen.getByRole("heading", { name: "Limits" }));
    expect(screen.getByLabelText(MOST)).not.toBeVisible();
    await save();
    expect(await screen.findByText("the daemon says no")).toBeVisible();
    expect(screen.getByLabelText(MOST)).toBeInvalid();
  });

  it("disables the resolver's number while the resolver is off, and says why", async () => {
    settings = { name: "demo", run: { resolve_blocks: true } }; // needs both switches
    await show();
    const field = screen.getByLabelText(RESOLVER);
    expect(field).toBeDisabled();
    expect(field).toHaveAccessibleDescription(
      expect.stringContaining("without it no resolver acts"),
    );
    await userEvent.click(
      screen.getByLabelText(
        "Merge without asking me, and keep going past blocked tickets",
      ),
    );
    expect(screen.getByLabelText(RESOLVER)).toBeEnabled();
  });

  it("says when a run in progress uses it", async () => {
    active = true;
    await show();
    expect(await screen.findByText(NEXT_START)).toBeVisible();
  });
});

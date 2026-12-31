import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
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

const withEtag = (data: unknown, etag: string) =>
  Promise.resolve({
    data,
    response: new Response(null, { headers: { ETag: etag } }),
  });
const echo = (_path: string, init?: unknown) =>
  withEtag((init as { body: unknown }).body, '"e2"');

const TOGGLE = "Merge without asking me, and keep going past blocked tickets";
const UNVERIFIED = "Merge when some items couldn't be verified";
const WAIVERS = [
  "Merge changes to protected paths",
  "Merge changes that add dependencies",
  "Merge when the review can't be read",
  "Merge tickets whose criteria no gate checks",
  UNVERIFIED,
];
const OFF =
  "Turn on unattended mode first: these only apply to unattended runs";
const RESOLVER = "Let an agent resolve blocked tickets";
const RESOLVER_MERGE = "Merge tickets the resolver changed without asking";
let settings: Record<string, unknown>;
let failSettings: DaemonError | null;

function apiError(status: number, extra: Partial<Record<string, unknown>>) {
  return new DaemonError({
    kind: "api",
    status,
    code: status === 412 ? "edit_conflict" : "validation_error",
    message: "",
    field: null,
    etag: null,
    current: null,
    ...extra,
  });
}

function show() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ProjectSettings project="demo" busy={null} onDirtyChange={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const sentBody = (call = 0) =>
  (PUT.mock.calls[call]?.[1] as { body: { settings: Record<string, unknown> } })
    .body.settings;
const save = () =>
  userEvent.click(screen.getByRole("button", { name: "Save" }));

describe("Settings tab · Unattended mode", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    settings = { name: "demo" };
    failSettings = null;
    GET.mockImplementation((path) => {
      if (path === "/api/agents") {
        return Promise.resolve({
          data: {
            backends: [
              {
                name: "claude-code-cli",
                installed: true,
                logged_in: true,
                reason: null,
              },
            ],
            graphify: { state: "unavailable", version: null, size: null },
          },
        });
      }
      if (path === "/api/projects/{name}/settings") {
        return failSettings
          ? Promise.reject(failSettings)
          : withEtag({ settings }, '"e1"');
      }
      throw new Error(`unexpected GET ${path}`);
    });
  });

  it("renders the toggle, one checkbox per accepted rule and both budgets", async () => {
    show();
    expect(await screen.findByLabelText(TOGGLE)).not.toBeChecked();
    const waivers = within(
      screen.getByRole("group", { name: "Also waive these checks" }),
    ).getAllByRole("checkbox");
    expect(waivers.map((box) => box.closest("label")?.textContent)).toEqual(
      WAIVERS,
    );
    // Rules the daemon refuses in run.unattended_allow are never offered.
    for (const refused of [/secret/i, /test guard/i, /repo safety/i]) {
      expect(screen.queryByLabelText(refused)).toBeNull();
    }
    expect(screen.getByLabelText("Token ceiling")).toHaveValue("");
    expect(screen.getByLabelText("Minute ceiling")).toHaveValue("");
  });

  it("with the toggle off, every dependent control is disabled and says why", async () => {
    show();
    await screen.findByLabelText(TOGGLE);
    for (const name of [
      RESOLVER,
      RESOLVER_MERGE,
      ...WAIVERS,
      "Token ceiling",
      "Minute ceiling",
    ]) {
      const control = screen.getByLabelText(name);
      expect(control).toBeDisabled();
      expect(control).toHaveAccessibleDescription(expect.stringContaining(OFF));
      // Its focusable wrapper carries the tooltip, so keyboard users reach it.
      expect(control.closest("[tabindex='0']")).toHaveAttribute("title", OFF);
    }
  });

  it("turning it on enables them and saves what the daemon expects", async () => {
    PUT.mockImplementation(echo);
    show();
    await userEvent.click(await screen.findByLabelText(TOGGLE));
    const tokens = screen.getByLabelText("Token ceiling");
    expect(tokens).toBeEnabled();
    expect(screen.getByLabelText(WAIVERS[0] ?? "")).toBeEnabled();
    expect(screen.queryByRole("tooltip", { name: OFF })).toBeNull();
    await userEvent.type(tokens, "200000");
    await save();
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledTimes(1);
    });
    expect(sentBody()).toEqual({
      name: "demo",
      run: { unattended: true, budget_tokens: 200000 },
    });
  });

  it("the resolver is its own setting, off, and says what it allows", async () => {
    settings = { name: "demo", run: { unattended: true } };
    PUT.mockImplementation(echo);
    show();
    const box = await screen.findByLabelText(
      "Let an agent resolve blocked tickets",
    );
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(
      "Allows an agent to edit this project's acceptance criteria while you are away.",
    );
    await userEvent.click(box);
    await save();
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledTimes(1);
    });
    expect(sentBody()).toEqual({
      name: "demo",
      run: { unattended: true, resolve_blocks: true },
    });
  });

  it("merging what the resolver changed is a toggle beside it, saved as a rule", async () => {
    settings = {
      name: "demo",
      run: { unattended: true, resolve_blocks: true },
    };
    PUT.mockImplementation(echo);
    show();
    const box = await screen.findByLabelText(RESOLVER_MERGE);
    expect(box).toBeEnabled();
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(
      "The gates and the reviewer still have to pass. You can see every change afterwards.",
    );
    await userEvent.click(box);
    expect(box).toBeChecked();
    await save();
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledTimes(1);
    });
    expect(sentBody()).toEqual({
      name: "demo",
      run: {
        unattended: true,
        resolve_blocks: true,
        unattended_allow: ["resolver_touched"],
      },
    });
    await userEvent.click(box);
    expect(box).not.toBeChecked();
    await save();
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledTimes(2);
    });
    expect(sentBody(1)).toMatchObject({ run: { unattended_allow: [] } });
  });

  it("with the resolver off, that toggle is disabled and says why", async () => {
    settings = { name: "demo", run: { unattended: true } };
    show();
    const box = await screen.findByLabelText(RESOLVER_MERGE);
    expect(box).toBeDisabled();
    expect(box).toHaveAccessibleDescription(/^Turn on “Let an agent resolve/);
    expect(box.closest("label")).toHaveClass("text-ink-muted");
    await userEvent.click(screen.getByLabelText(RESOLVER));
    expect(screen.getByLabelText(RESOLVER_MERGE)).toBeEnabled();
  });

  it("a waiver takes a confirm; dismissing it leaves it off and saves nothing", async () => {
    settings = { name: "demo", run: { unattended: true } };
    show();
    const box = await screen.findByLabelText(
      "Merge changes that add dependencies",
    );
    await userEvent.click(box);
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(
      "Waive “Merge changes that add dependencies”?",
    );
    expect(dialog).toHaveTextContent(
      "adds a package to a manifest or lockfile merges without anyone checking",
    );
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Keep going" }),
    );
    expect(box).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(PUT).not.toHaveBeenCalled();

    await userEvent.click(box);
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Waive this check",
      }),
    );
    expect(box).toBeChecked();
  });

  it("unverified items: off, explained, and waived only once confirmed", async () => {
    settings = { name: "demo", run: { unattended: true } };
    PUT.mockImplementation(echo);
    show();
    const box = await screen.findByLabelText(UNVERIFIED);
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(
      'If every gate passes and nothing is marked "not met", the ticket merges and is marked as having unverified items. A real gap in those items can slip through.',
    );
    await userEvent.click(box);
    expect(box).not.toBeChecked();
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("A real gap in those items can slip");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Waive this check" }),
    );
    expect(box).toBeChecked();
    await save();
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledTimes(1);
    });
    expect(sentBody()).toMatchObject({
      run: { unattended_allow: ["unverified_items"] },
    });
    await userEvent.click(box);
    expect(box).not.toBeChecked();
  });

  it("the header names the waivers set", async () => {
    settings = {
      name: "demo",
      run: {
        unattended: true,
        unattended_allow: ["needs_human", "protected_paths"],
      },
    };
    show();
    expect(
      await screen.findByText(
        "2 waived: Merge changes to protected paths; Merge when the review can't be read",
      ),
    ).toBeInTheDocument();
  });

  it("a 412 shows the Reload / Keep mine bar", async () => {
    PUT.mockRejectedValueOnce(
      apiError(412, {
        etag: '"disk"',
        current: { settings: { name: "demo" } },
      }),
    );
    show();
    await userEvent.click(await screen.findByLabelText(TOGGLE));
    await save();
    const bar = await screen.findByRole("alert");
    expect(bar).toHaveTextContent("project.yaml changed on disk");
    expect(within(bar).getByRole("button", { name: "Reload" })).toBeVisible();
    expect(
      within(bar).getByRole("button", { name: "Keep mine" }),
    ).toBeVisible();
  });

  it("a 422 on a budget shows next to that budget", async () => {
    settings = { name: "demo", run: { unattended: true } };
    PUT.mockRejectedValueOnce(
      apiError(422, {
        field: "run.budget_minutes",
        message:
          "project.yaml: run.budget_minutes: Input should be greater than or equal to 1",
      }),
    );
    show();
    const minutes = await screen.findByLabelText("Minute ceiling");
    await userEvent.type(minutes, "0");
    await save();
    await waitFor(() => {
      expect(minutes).toHaveAttribute("aria-invalid", "true");
    });
    expect(minutes).toHaveAccessibleDescription(
      "Input should be greater than or equal to 1",
    );
    expect(screen.getByLabelText("Token ceiling")).toHaveAttribute(
      "aria-invalid",
      "false",
    );
  });

  it("an emptied budget saves as no ceiling and comes back empty", async () => {
    settings = { name: "demo", run: { unattended: true, budget_tokens: 9000 } };
    PUT.mockImplementation(echo);
    show();
    const tokens = await screen.findByLabelText("Token ceiling");
    expect(tokens).toHaveValue("9000");
    expect(tokens).toHaveAttribute("placeholder", "No ceiling");
    await userEvent.clear(tokens);
    await save();
    await waitFor(() => {
      expect(screen.getByText("Saved")).toBeInTheDocument();
    });
    expect(sentBody()).toEqual({ name: "demo", run: { unattended: true } });
    expect(tokens).toHaveValue("");
  });

  it("shows loading, then an error, without a half-drawn section", async () => {
    failSettings = apiError(500, { message: "boom" });
    show();
    expect(screen.getByText("Loading project.yaml…")).toBeInTheDocument();
    expect(screen.queryByLabelText(TOGGLE)).toBeNull();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the settings",
    );
    expect(screen.queryByLabelText(TOGGLE)).toBeNull();
  });

  it("says what off means when project.yaml sets nothing", async () => {
    show();
    expect(
      await screen.findByText(/Off: every approval waits for you/),
    ).toBeInTheDocument();
  });
});

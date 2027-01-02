import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "@/shared/api";

import { ProjectSettings } from "./ProjectSettings";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), PUT: vi.fn(), POST: vi.fn() } };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const PUT = vi.mocked(api.PUT) as unknown as ReturnType<typeof vi.fn<Handler>>;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;

const CODEX = ["low", "medium", "high", "xhigh"];
const CLAUDE = [...CODEX, "max"];
const READY = { installed: true, logged_in: true, reason: null };
let agents: Record<string, unknown>;

const answer = (etag: string) =>
  Promise.resolve({
    data: { settings: { name: "demo", agents } },
    response: new Response(null, { headers: { ETag: etag } }),
  });

async function show() {
  const view = render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ProjectSettings project="demo" busy={null} onDirtyChange={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByLabelText("Planner effort");
  return view;
}

const effort = (role: string) => screen.getByLabelText(`${role} effort`);
const options = (role: string) =>
  within(effort(role))
    .getAllByRole("option")
    .map((option) => option.textContent);
const save = async () => {
  // A named endpoint's context window has a Save of its own, further up.
  const button = screen.getAllByRole("button", { name: "Save" }).at(-1);
  await userEvent.click(button as HTMLElement);
  await vi.waitFor(() => {
    expect(PUT).toHaveBeenCalled();
  });
};

describe("Settings tab · effort", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    agents = { backends: { "claude-code-cli": { model: "claude-opus-5-6" } } };
    GET.mockImplementation((path) => {
      switch (path) {
        case "/api/agents":
          return Promise.resolve({
            data: {
              backends: [
                { name: "claude-code-cli", effort_levels: CLAUDE, ...READY },
                { name: "codex-cli", effort_levels: CODEX, ...READY },
              ],
            },
          });
        case "/api/projects/{name}/settings":
          return answer('"e1"');
        case "/api/projects/{name}/agents/models":
          return Promise.resolve({
            data: { models: [], source: "none", version: null, reason: "none" },
          });
        case "/api/settings/endpoints":
          return Promise.resolve({ data: [], response: new Response() });
        default:
          throw new Error(`unexpected GET ${path}`);
      }
    });
    PUT.mockImplementation((_path, init) => {
      agents = (
        init as {
          body: { settings: { agents: Record<string, unknown> } };
        }
      ).body.settings.agents;
      return answer('"e2"');
    });
  });

  it("offers the levels of the role's backend, the model's default first", async () => {
    agents.reviewer = "codex-cli";
    await show();
    expect(options("Planner")).toEqual(["Model's default", ...CLAUDE]);
    expect(options("Reviewer")).toEqual(["Model's default", ...CODEX]);
    expect(effort("Planner")).toHaveValue("");
    expect(effort("Planner")).toHaveAccessibleDescription(
      "If the model doesn't have this level, Claude Code uses the next lower one.",
    );
    expect(effort("Reviewer")).toHaveAccessibleDescription(
      "Not every model has every level. Test shows whether it works.",
    );
  });

  it("keeps the level through a save and a reload, and can take it out again", async () => {
    const view = await show();
    await userEvent.selectOptions(effort("Implementer"), "high");
    await save();
    expect(agents.implementer).toEqual({ effort: "high" });
    view.unmount();
    await show();
    expect(effort("Implementer")).toHaveValue("high");
    await userEvent.selectOptions(effort("Implementer"), "");
    PUT.mockClear();
    await save();
    expect(agents).not.toHaveProperty("implementer");
  });

  it("goes back to the default and says so when the new backend lacks the level", async () => {
    agents.planner = { effort: "max" };
    agents.reviewer = { effort: "high" };
    await show();
    const text =
      "Codex has no level max, so this is back to the model's default.";
    // Through the default backend: both roles move, and only max is gone.
    await userEvent.selectOptions(
      screen.getByLabelText("Default backend"),
      "codex-cli",
    );
    expect(effort("Planner")).toHaveValue("");
    expect(effort("Reviewer")).toHaveValue("high");
    expect(screen.getByText(text)).toHaveAttribute("role", "status");
    await userEvent.selectOptions(effort("Planner"), "low");
    expect(screen.queryByText(text)).not.toBeInTheDocument();
    await save();
    expect(agents).toMatchObject({
      default: "codex-cli",
      planner: { effort: "low" },
      reviewer: { effort: "high" },
    });
  });

  it("says so for a change of the role's own backend too", async () => {
    agents.planner = { effort: "max" };
    await show();
    await userEvent.selectOptions(
      screen.getByLabelText("Planner backend"),
      "codex-cli",
    );
    expect(effort("Planner")).toHaveValue("");
    expect(screen.getByText(/^Codex has no level max/)).toBeVisible();
    await save();
    expect(agents.planner).toBe("codex-cli");
  });

  it("is disabled with a named endpoint and says why", async () => {
    agents.planner = { backend: "codex-cli", effort: "high" };
    await show();
    await userEvent.selectOptions(
      screen.getByLabelText("Planner runs through"),
      "custom",
    );
    expect(effort("Planner")).toBeDisabled();
    expect(effort("Planner")).toHaveValue("");
    expect(effort("Planner")).toHaveAccessibleDescription(
      "A custom endpoint takes no effort level.",
    );
    await save();
    expect(agents.planner).toBe("codex-cli");
  });

  it("is disabled with a base URL, and isn't saved with one", async () => {
    agents.planner = { effort: "high" };
    await show();
    await userEvent.click(screen.getByText("Advanced"));
    await userEvent.type(
      screen.getByLabelText("Claude Code base URL"),
      "http://localhost:11434",
    );
    expect(effort("Planner")).toBeDisabled();
    expect(effort("Planner")).toHaveAccessibleDescription(
      "Claude Code has a base URL under Advanced, and a custom endpoint takes no effort level.",
    );
    await save();
    expect(agents).not.toHaveProperty("planner");
  });

  it("tests with the chosen level, and a new level clears the result", async () => {
    const message = "claude-code-cli did not answer at effort xhigh";
    POST.mockResolvedValue({
      data: {
        outcome: "no_answer",
        message,
        model_requested: "claude-opus-5-6",
        model_used: null,
      },
    });
    await show();
    await userEvent.selectOptions(effort("Planner"), "xhigh");
    await userEvent.click(
      screen.getByRole("button", { name: "Test Planner model" }),
    );
    expect(await screen.findByText(`${message}.`)).toHaveClass("text-danger");
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/agents/test", {
      params: { path: { name: "demo" } },
      body: {
        backend: "claude-code-cli",
        model: "claude-opus-5-6",
        base_url: null,
        effort: "xhigh",
      },
    });
    await userEvent.selectOptions(effort("Planner"), "low");
    expect(screen.queryByText(`${message}.`)).not.toBeInTheDocument();
  });
});

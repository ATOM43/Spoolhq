import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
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

const SHIPPED = {
  models: ["claude-opus-5-5", "claude-sonnet-5-5"],
  source: "shipped",
  version: "2026.12.05",
  reason: null,
};
let settings: Record<string, unknown>;
let models: Record<string, unknown>;

function show() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ProjectSettings project="demo" busy={null} onDirtyChange={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const withBackendModel = (model: string) => ({
  name: "demo",
  agents: { backends: { "claude-code-cli": { model } } },
});

describe("Settings tab · model picker", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    settings = withBackendModel("claude-opus-5-5");
    models = SHIPPED;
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
        return Promise.resolve({
          data: { settings },
          response: new Response(null, { headers: { ETag: '"e1"' } }),
        });
      }
      if (path === "/api/projects/{name}/agents/models") {
        return Promise.resolve({ data: models });
      }
      throw new Error(`unexpected GET ${path}`);
    });
    PUT.mockImplementation((_path, init) => {
      settings = (init as { body: { settings: Record<string, unknown> } }).body
        .settings;
      return Promise.resolve({
        data: { settings },
        response: new Response(null, { headers: { ETag: '"e2"' } }),
      });
    });
  });

  it("suggests models and keeps a typed one that isn't listed, through a save and a reload", async () => {
    const view = show();
    const input = await screen.findByLabelText("Implementer model");
    const list = document.getElementById(input.getAttribute("list") ?? "");
    await vi.waitFor(() => {
      expect(
        [...(list?.querySelectorAll("option") ?? [])].map((o) => o.value),
      ).toEqual(SHIPPED.models);
    });
    await userEvent.type(input, "my-local-model");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await vi.waitFor(() => {
      expect(PUT).toHaveBeenCalled();
    });
    expect(record(settings.agents).implementer).toEqual({
      model: "my-local-model",
    });
    view.unmount();
    show();
    expect(await screen.findByLabelText("Implementer model")).toHaveValue(
      "my-local-model",
    );
  });

  it("says where the list came from", async () => {
    show();
    expect(
      (
        await screen.findAllByText(
          "Suggestions shipped with SpoolHQ (list 2026.12.05).",
        )
      ).length,
    ).toBe(3);
  });

  it("says a live list without an endpoint came from the CLI's login", async () => {
    models = {
      models: ["gpt-6-luna"],
      source: "live",
      version: null,
      reason: null,
    };
    show();
    expect(
      (
        await screen.findAllByText(
          /^Suggestions fetched live from .+ for this login\.$/,
        )
      ).length,
    ).toBe(3);
  });

  it("keeps the field typeable and gives the reason when the list is empty", async () => {
    models = {
      models: [],
      source: "none",
      version: null,
      reason: "the endpoint did not answer",
    };
    show();
    expect(
      (
        await screen.findAllByText(
          "No suggestions: the endpoint did not answer. Type a model name.",
        )
      ).length,
    ).toBe(3);
    const input = screen.getByLabelText("Reviewer model");
    await userEvent.type(input, "qwen4");
    expect(input).toHaveValue("qwen4");
  });

  it("flags an empty model as a problem", async () => {
    settings = { name: "demo", agents: {} };
    show();
    const input = await screen.findByLabelText("Planner model");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription(
      expect.stringContaining("No model set: a run will refuse to start."),
    );
  });

  it("disables Test without a model and says why to assistive technology", async () => {
    settings = { name: "demo", agents: {} };
    show();
    const button = await screen.findByRole("button", {
      name: "Test Planner model",
    });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(
      "Set a model first: the test runs with it.",
    );
    expect(POST).not.toHaveBeenCalled();
  });

  it("shows the test's outcome, and a model mismatch apart from success", async () => {
    POST.mockResolvedValueOnce({
      data: {
        outcome: "works",
        message: "claude-opus-5-5 works",
        model_requested: "claude-opus-5-5",
        model_used: "claude-opus-5-5",
      },
    }).mockResolvedValueOnce({
      data: {
        outcome: "works",
        message:
          "It works, but claude-code-cli used claude-fable-5-2, not claude-opus-5-5",
        model_requested: "claude-opus-5-5",
        model_used: "claude-fable-5-2",
      },
    });
    show();
    const button = await screen.findByRole("button", {
      name: "Test Implementer model",
    });
    await userEvent.click(button);
    const ok = await screen.findByText("claude-opus-5-5 works.");
    expect(ok).toHaveClass("text-success");
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/agents/test", {
      params: { path: { name: "demo" } },
      body: {
        backend: "claude-code-cli",
        model: "claude-opus-5-5",
        base_url: null,
      },
    });
    await userEvent.click(button);
    const mismatch = await screen.findByText(/^Model mismatch:/);
    expect(mismatch).toHaveClass("text-warning");
    expect(mismatch).not.toHaveClass("text-success");
  });
});

function record(value: unknown): Record<string, unknown> {
  return value as Record<string, unknown>;
}

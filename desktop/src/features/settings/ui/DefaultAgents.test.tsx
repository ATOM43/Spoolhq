import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "@/shared/api";

import { withDefaults } from "../model/defaults";
import { useProjectSettingsRequests } from "../model/open";
import { SET_UP_FIRST } from "../model/queries";
import { AgentsProblem } from "./AgentsProblem";
import { DefaultAgents } from "./DefaultAgents";
import { OpenSettingsLink } from "./OpenSettingsLink";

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
const ok = (data: unknown) =>
  Promise.resolve({
    data,
    response: new Response(null, { headers: { ETag: '"e1"' } }),
  });

const REASON = "No model is set for claude-code-cli";
let defaults: { default_backend: string | null; default_model: string | null };
let project: Record<string, unknown>;
let installed: boolean;

const show = (ui: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  defaults = { default_backend: null, default_model: "claude-opus-5-6" };
  project = { name: "demo", agents_problem: REASON, needs_model: true };
  installed = true;
  GET.mockImplementation((path) => {
    switch (path) {
      case "/api/settings/agents":
        return ok(defaults);
      case "/api/settings":
        return ok({ secrets: {} });
      case "/api/agents":
        return ok({ backends: [{ installed, logged_in: true }] });
      case "/api/agents/models":
        return ok({ source: "built_in", models: ["claude-opus-5-6"] });
      case "/api/projects/{name}":
        return ok({
          plan: { place: "machine", open_move: null, gone: false },
          ...project,
        });
      case "/api/projects/{name}/settings":
        return ok({
          settings: {
            name: "demo",
            agents: { backends: { "codex-cli": { model: "x" } } },
          },
        });
    }
    throw new Error(`unexpected GET ${path}`);
  });
  PUT.mockImplementation((_path, init) => ok((init as { body: unknown }).body));
  POST.mockReturnValue(ok({ ok: true, message: "", seconds: 1 }));
});

describe("default for new projects", () => {
  it("saves both values, and tests the model without a project", async () => {
    show(<DefaultAgents backends={[]} />);
    const model = await screen.findByLabelText("Default model");
    expect(model).toHaveValue("claude-opus-5-6");
    const save = screen.getByRole("button", { name: "Save default" });
    expect(save).toHaveAccessibleDescription("No changes to save");
    await userEvent.click(screen.getByRole("button", { name: /^Test/ }));
    expect(POST).toHaveBeenCalledWith("/api/agents/test", expect.anything());

    await userEvent.clear(model);
    await userEvent.type(model, "claude-sonnet-5-6");
    await userEvent.click(screen.getByRole("button", { name: "Save default" }));
    expect(PUT).toHaveBeenCalledWith("/api/settings/agents", {
      body: { default_backend: null, default_model: "claude-sonnet-5-6" },
    });
  });

  it("goes into a project's settings beside what is there", () => {
    const settings = {
      name: "demo",
      agents: { backends: { "codex-cli": { model: "x" } } },
    };
    expect(withDefaults(settings, defaults)).toEqual({
      name: "demo",
      agents: {
        default: "claude-code-cli",
        backends: {
          "codex-cli": { model: "x" },
          "claude-code-cli": { model: "claude-opus-5-6" },
        },
      },
    });
  });
});

describe("a project whose agents can't start", () => {
  function Page({ onOpen }: { onOpen: () => void }) {
    useProjectSettingsRequests(onOpen);
    return <AgentsProblem project="demo" />;
  }

  it("says why, links to its settings, and takes the user's default", async () => {
    const onOpen = vi.fn();
    show(<Page onOpen={onOpen} />);
    expect(await screen.findByText(REASON)).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Open this project's agent settings",
      }),
    );
    expect(onOpen).toHaveBeenCalledTimes(1);
    await userEvent.click(
      await screen.findByRole("button", { name: "Use my default" }),
    );
    await waitFor(() => {
      expect(PUT).toHaveBeenCalledWith(
        "/api/projects/{name}/settings",
        expect.objectContaining({
          body: {
            settings: withDefaults(
              {
                name: "demo",
                agents: { backends: { "codex-cli": { model: "x" } } },
              },
              defaults,
            ),
          },
        }),
      );
    });
  });

  it("offers no default when there is none, or when another thing is wrong", async () => {
    defaults = { default_backend: "codex-cli", default_model: null };
    show(<AgentsProblem project="demo" />);
    await screen.findByText(REASON);
    await waitFor(() => {
      expect(GET).toHaveBeenCalledWith("/api/settings/agents");
    });
    expect(screen.queryByRole("button", { name: "Use my default" })).toBeNull();
  });

  it("shows nothing for a working setup", async () => {
    project = { name: "demo", agents_problem: null, needs_model: false };
    const { container } = show(<AgentsProblem project="demo" />);
    await waitFor(() => {
      expect(GET).toHaveBeenCalledWith(
        "/api/projects/{name}",
        expect.anything(),
      );
    });
    expect(container).toBeEmptyDOMElement();
  });

  it("links why no plan can set the commands up to the project's settings", async () => {
    const reason = "SpoolHQ can't set up tests: it uses Poetry";
    project = {
      name: "demo",
      agents_problem: null,
      needs_model: false,
      setup_refusal: reason,
    };
    show(<OpenSettingsLink reason={reason} project="demo" />);
    expect(
      await screen.findByRole("button", { name: "Open Settings" }),
    ).toBeInTheDocument();
  });

  it("links by the reason: the app's settings, the project's, or nothing", async () => {
    show(
      <>
        <OpenSettingsLink reason={SET_UP_FIRST} project="demo" />
        <OpenSettingsLink reason={REASON} project="demo" />
        <OpenSettingsLink reason="Write a spec first" project="demo" />
      </>,
    );
    expect(
      await screen.findByRole("button", { name: "Open agent settings" }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(2);
  });
});

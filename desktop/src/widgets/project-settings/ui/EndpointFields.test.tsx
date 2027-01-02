import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, type Schemas } from "@/shared/api";

import type { RoleFields } from "../model/agents-form";
import { EndpointFields } from "./EndpointFields";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), PUT: vi.fn() } };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const PUT = vi.mocked(api.PUT) as unknown as ReturnType<typeof vi.fn<Handler>>;

type Endpoint = Schemas["EndpointView"];

function endpoint(extra: Partial<Endpoint> = {}): Endpoint {
  return {
    name: "local-llm",
    base_url: "http://127.0.0.1:11434/v1",
    wire_api: "responses",
    label: "llama-swap",
    key_set: true,
    last_test: {
      at: new Date().toISOString(),
      reachable: { passed: true, message: "reachable; it lists 2 models" },
      calls_tools: {
        passed: true,
        message: "qwythos-coder called the test tool",
      },
      models: ["qwythos-coder", "qwen36-35b"],
    },
    context_windows: {},
    ...extra,
  };
}

function serve(result: Promise<unknown>) {
  GET.mockImplementation((path) => {
    if (path === "/api/settings/endpoints") {
      return result;
    }
    throw new Error(`unexpected GET ${path}`);
  });
}

const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });

function Harness({ initial }: { initial: RoleFields }) {
  const [fields, setFields] = useState(initial);
  return (
    <EndpointFields
      title="Implementer"
      backend="codex-cli"
      fields={fields}
      onChange={setFields}
    />
  );
}

function show(initial: Partial<RoleFields> = {}) {
  const fields: RoleFields = {
    backend: "codex-cli",
    model: "",
    effort: "",
    dropped: "",
    endpoint: "",
    custom: true,
    ...initial,
  };
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <Harness initial={fields} />
    </QueryClientProvider>,
  );
}

describe("Settings tab · a role's custom endpoint", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("disables the model dropdown until an endpoint is chosen, saying why", async () => {
    serve(ok([endpoint()]));
    show();
    const model = await screen.findByLabelText("Implementer model");
    await screen.findByLabelText("Implementer endpoint");
    expect(model).toBeDisabled();
    expect(
      screen.getByText(
        "Choose an endpoint first: its models come from its last test.",
      ),
    ).toBeInTheDocument();

    await userEvent.selectOptions(
      screen.getByLabelText("Implementer endpoint"),
      "local-llm",
    );
    expect(screen.getByLabelText("Implementer model")).toBeEnabled();
    expect(
      screen.getByText("Last test passed: reachable, calls tools"),
    ).toBeInTheDocument();
    await userEvent.selectOptions(
      screen.getByLabelText("Implementer model"),
      "qwythos-coder",
    );
    expect(screen.getByLabelText("Implementer model")).toHaveValue(
      "qwythos-coder",
    );
  });

  it("keeps a saved endpoint this machine lacks and names it as the run refusal does", async () => {
    serve(ok([endpoint()]));
    show({ endpoint: "gone", model: "qwythos-coder" });
    expect(
      await screen.findByText(
        "endpoint 'gone' is not defined on this machine; define it in Settings → Agents on this machine",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Implementer endpoint")).toHaveValue("gone");
    expect(screen.getByLabelText("Implementer endpoint")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(
      screen.getByRole("button", { name: "Open Settings → Agents" }),
    ).toBeInTheDocument();
  });

  it("shows a chat endpoint as unusable with Codex and doesn't let it be chosen", async () => {
    serve(
      ok([
        endpoint(),
        endpoint({ name: "old", label: null, wire_api: "chat" }),
      ]),
    );
    show();
    const option = await screen.findByRole("option", {
      name: "old (unusable with Codex: wire API chat)",
    });
    expect(option).toBeDisabled();
    expect(
      screen.getByText(
        "Endpoints on wire API chat can't be chosen: Codex accepts responses only.",
      ),
    ).toBeInTheDocument();
  });

  it("names a saved chat endpoint with the run refusal's words", async () => {
    serve(ok([endpoint({ wire_api: "chat" })]));
    show({ endpoint: "local-llm" });
    expect(
      await screen.findByText(
        "endpoint 'local-llm' uses wire API chat, but Codex accepts responses only; change the endpoint to responses or pick another backend",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Implementer model")).toBeDisabled();
  });

  it("shows both dropdowns loading", () => {
    serve(new Promise(() => undefined));
    show({ endpoint: "local-llm" });
    expect(
      screen.getAllByText("Loading this machine's endpoints…").length,
    ).toBeGreaterThan(0);
    expect(screen.getByLabelText("Implementer model")).toBeDisabled();
    expect(
      screen.getByRole("option", { name: "Loading models…" }),
    ).toBeInTheDocument();
  });

  it("shows both dropdowns failing, with a retry", async () => {
    serve(Promise.reject(new Error("daemon down")));
    show({ endpoint: "local-llm" });
    expect(
      await screen.findByText("Couldn't load endpoints: daemon down"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByLabelText("Implementer model")).toBeDisabled();
    expect(
      screen.getByText(
        "Couldn't load this machine's endpoints, so there are no models to list.",
      ),
    ).toBeInTheDocument();
  });

  it("shows both dropdowns empty, each with a way forward", async () => {
    serve(ok([endpoint({ last_test: null })]));
    show({ endpoint: "local-llm" });
    expect(await screen.findByText("Not tested yet")).toBeInTheDocument();
    // No stored models: the model is typed instead of picked.
    const model = screen.getByLabelText("Implementer model");
    expect(model.tagName).toBe("INPUT");
    expect(
      screen.getByText(/last test listed no models\. Type one, or run Test/),
    ).toBeInTheDocument();

    vi.clearAllMocks();
    serve(ok([]));
    show();
    expect(
      await screen.findByText("No custom endpoints on this machine yet."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Open Settings → Agents" }),
    ).toBeInTheDocument();
  });

  it("saves a model's context window on this machine's endpoint", async () => {
    serve(ok([endpoint()]));
    PUT.mockReturnValue(
      ok(endpoint({ context_windows: { "qwythos-coder": 24576 } })),
    );
    show({ endpoint: "local-llm", model: "qwythos-coder" });
    await screen.findByText("Last test passed: reachable, calls tools");
    const field = await screen.findByLabelText(
      "Context window (tokens, optional)",
    );
    await userEvent.type(field, "24576");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(PUT).toHaveBeenCalledWith(
      "/api/settings/endpoints/{name}/context-window",
      {
        params: { path: { name: "local-llm" } },
        body: { model: "qwythos-coder", context_window: 24576 },
      },
    );
    expect(
      await screen.findByText("Saved on this machine"),
    ).toBeInTheDocument();
  });
});

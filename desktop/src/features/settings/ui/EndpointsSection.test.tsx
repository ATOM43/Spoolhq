import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, type Schemas } from "@/shared/api";

import { EndpointsSection } from "./EndpointsSection";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return {
    ...actual,
    api: { GET: vi.fn(), PUT: vi.fn(), POST: vi.fn(), DELETE: vi.fn() },
  };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
const DELETE = vi.mocked(api.DELETE) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;

type Endpoint = Schemas["EndpointView"];
type LastTest = Schemas["LastTest"];

const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });
const KEY = "sk-stored-key-never-shown";

const PASSED: LastTest = {
  at: new Date().toISOString(),
  reachable: { passed: true, message: "reachable; it lists 1 models" },
  calls_tools: { passed: true, message: "qwen3 called the test tool" },
  models: ["qwen3"],
};
const FAILED: LastTest = {
  at: new Date().toISOString(),
  reachable: { passed: false, message: "no answer within 3 s" },
  calls_tools: {
    passed: false,
    message:
      "This endpoint answers but cannot call tools, so a run would fail: qwen3 answered without calling it",
  },
  models: null,
};

function endpoint(extra: Partial<Endpoint> = {}): Endpoint {
  return {
    name: "local",
    base_url: "http://127.0.0.1:8080/v1",
    wire_api: "responses",
    label: "Llama",
    key_set: true,
    last_test: null,
    context_windows: {},
    ...extra,
  };
}

function renderSection() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <EndpointsSection />
    </QueryClientProvider>,
  );
}

function testButton() {
  return screen.getByRole("button", { name: "Test" });
}

describe("EndpointsSection", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows the loading, then the empty state", async () => {
    let answer: (value: unknown) => void = () => undefined;
    GET.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    renderSection();
    expect(screen.getByText("Loading endpoints…")).toBeInTheDocument();
    answer({ data: [], response: new Response() });
    expect(await screen.findByText("No custom endpoints")).toBeInTheDocument();
  });

  it("shows the error state with a retry", async () => {
    GET.mockRejectedValue(new Error("daemon down"));
    renderSection();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load the endpoints: daemon down");
    expect(
      within(alert).getByRole("button", { name: "Retry" }),
    ).toBeInTheDocument();
  });

  it("disables Test without a name or base URL, and says why", async () => {
    GET.mockReturnValue(ok([]));
    renderSection();
    await screen.findByText("No custom endpoints");
    await userEvent.click(screen.getByRole("button", { name: "Add endpoint" }));
    expect(testButton()).toBeDisabled();
    expect(testButton()).toHaveAccessibleDescription(
      "Fill in the name and base URL first",
    );
    await userEvent.type(screen.getByLabelText("Name"), "local");
    expect(testButton()).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(
      screen.getByLabelText("Base URL"),
      "http://127.0.0.1:8080/v1",
    );
    expect(testButton()).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Name"), "local");
    expect(testButton()).toBeEnabled();
  });

  it.each([
    ["passed", PASSED],
    ["failed", FAILED],
  ])(
    "renders both probe results as icon + label when they %s",
    async (word, result) => {
      GET.mockReturnValue(ok([endpoint()]));
      POST.mockReturnValue(ok(result));
      renderSection();
      await userEvent.click(
        await screen.findByRole("button", { name: "Edit" }),
      );
      await userEvent.click(testButton());
      const status = await screen.findByRole("status");
      for (const label of ["Reachable", "Calls tools"]) {
        const line = within(status).getByText(`${label}: ${word}`);
        expect(line.closest("p")?.querySelector("svg")).not.toBeNull();
      }
      if (word === "failed") {
        expect(status).toHaveTextContent(
          "cannot call tools, so a run would fail",
        );
      } else {
        expect(status).toHaveTextContent("qwen3");
      }
      expect(POST).toHaveBeenCalledWith("/api/settings/endpoints/test", {
        body: {
          name: "local",
          base_url: "http://127.0.0.1:8080/v1",
          wire_api: "responses",
          label: "Llama",
          key: null,
        },
      });
    },
  );

  it("never renders a stored key, and shows the last test", async () => {
    GET.mockReturnValue(ok([endpoint({ last_test: PASSED })]));
    renderSection();
    expect(await screen.findByText("Reachable: passed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const key = screen.getByLabelText("API key");
    expect(key).toHaveValue("");
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveAttribute(
      "placeholder",
      "Saved · paste a new value to replace it",
    );
    expect(document.body).not.toHaveTextContent(KEY);
  });

  it("asks before deleting and says the key goes too", async () => {
    GET.mockReturnValue(ok([endpoint()]));
    DELETE.mockReturnValue(ok(undefined));
    renderSection();
    await userEvent.click(
      await screen.findByRole("button", { name: "Delete" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Delete local?" });
    expect(dialog).toHaveTextContent("API key in the system keychain");
    expect(DELETE).not.toHaveBeenCalled();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Delete endpoint" }),
    );
    expect(DELETE).toHaveBeenCalledWith("/api/settings/endpoints/{name}", {
      params: { path: { name: "local" } },
    });
  });

  it("adds an endpoint with its key and drops the key afterwards", async () => {
    GET.mockReturnValue(ok([]));
    POST.mockReturnValue(ok(endpoint()));
    renderSection();
    await screen.findByText("No custom endpoints");
    await userEvent.click(screen.getByRole("button", { name: "Add endpoint" }));
    await userEvent.type(screen.getByLabelText("Name"), "local");
    await userEvent.type(
      screen.getByLabelText("Base URL"),
      "http://127.0.0.1:8080/v1",
    );
    await userEvent.type(screen.getByLabelText("API key"), "placeholder");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(POST).toHaveBeenCalledWith("/api/settings/endpoints", {
      body: {
        name: "local",
        base_url: "http://127.0.0.1:8080/v1",
        wire_api: "responses",
        label: null,
        key: "placeholder",
      },
    });
    expect(screen.queryByLabelText("API key")).not.toBeInTheDocument();
  });
});

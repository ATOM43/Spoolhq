import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { Confirmation } from "@/entities/project";
import { api, DaemonError, queryKeys } from "@/shared/api";

import { ConfirmCommands } from "./ConfirmCommands";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { POST: vi.fn() } };
});

const POST = vi.mocked(api.POST) as unknown as ReturnType<typeof vi.fn>;
const FIRST: Confirmation = {
  hash: "h1",
  first: true,
  changes: [
    { name: "commands.test", before: null, after: "just test" },
    { name: "limits.gate_retries", before: null, after: "3" },
  ],
};

function show(confirmation: Confirmation | null) {
  const client = new QueryClient();
  const reads = vi.spyOn(client, "invalidateQueries");
  const bar = (what: Confirmation | null) => (
    <QueryClientProvider client={client}>
      <ConfirmCommands project="demo" confirmation={what} />
    </QueryClientProvider>
  );
  const { rerender } = render(bar(confirmation));
  return {
    reads,
    update: (next: Confirmation | null) => {
      rerender(bar(next));
    },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

it("shows every value the first time, and sends the hash of what it showed", async () => {
  POST.mockResolvedValue({ data: undefined, response: new Response() });
  const { reads, update } = show(FIRST);
  const bar = screen.getByRole("region", { name: "Commands to confirm" });
  expect(bar).toHaveTextContent(
    "This project's commands come from its repository. Check them before anything runs.",
  );
  expect(bar).toHaveTextContent("confirm only a repository you trust");
  expect(within(bar).getByText("commands.test")).toBeInTheDocument();
  expect(within(bar).getByText("just test")).toBeInTheDocument();
  expect(within(bar).queryByText("Before")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
  expect(POST).toHaveBeenCalledWith("/api/projects/{name}/confirm", {
    params: { path: { name: "demo" } },
    body: { hash: "h1" },
  });
  expect(reads).toHaveBeenCalledWith({ queryKey: queryKeys.project("demo") });
  update(null);
  expect(screen.queryByRole("region")).toBeNull();
});

it("shows before and after of a change, removed values, and markup as text", () => {
  const long = "<img src=x onerror=alert(1)>" + "y".repeat(10_000);
  show({
    hash: "h2",
    first: false,
    changes: [
      { name: "commands.test", before: "just test", after: null },
      { name: "commands.lint", before: null, after: long },
    ],
  });
  expect(screen.getByText("just test")).toBeInTheDocument();
  expect(screen.getByText("removed")).toBeInTheDocument();
  expect(screen.getByText("not set")).toBeInTheDocument();
  expect(screen.getByText(long).tagName).toBe("PRE");
  expect(document.querySelector("img")).toBeNull();
});

it("says when the repository has other values by now, and reads them", async () => {
  POST.mockRejectedValue(
    new DaemonError({
      kind: "api",
      status: 409,
      code: "conflict",
      message: "The repository has other values by now. Check the new ones",
      field: null,
      etag: null,
      current: null,
    }),
  );
  const { reads } = show(FIRST);
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The repository has other values by now",
  );
  expect(reads).toHaveBeenCalledWith({ queryKey: queryKeys.project("demo") });
});

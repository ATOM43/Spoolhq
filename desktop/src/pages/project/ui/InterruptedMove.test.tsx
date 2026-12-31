import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { api, DaemonError } from "@/shared/api";
import { Toaster } from "@/shared/ui";

import { InterruptedMove } from "./InterruptedMove";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { POST: vi.fn() } };
});

const POST = vi.mocked(api.POST) as unknown as ReturnType<typeof vi.fn>;
type To = "machine" | "repository" | null;

function show(to: To) {
  const client = new QueryClient();
  const bar = (where: To) => (
    <QueryClientProvider client={client}>
      <InterruptedMove project="demo" to={where} />
      <Toaster />
    </QueryClientProvider>
  );
  const { rerender } = render(bar(to));
  return (next: To) => {
    rerender(bar(next));
  };
}

const again = () => screen.getByRole("button", { name: "Move again" });

beforeEach(() => {
  vi.clearAllMocks();
});

it("shows nothing without an open move", () => {
  show(null);
  expect(screen.queryByRole("region")).toBeNull();
});

it.each([
  ["repository", "The plan is in the repository"],
  ["machine", "The plan is on this machine"],
] as const)("moves again to the %s without a question", async (to, done) => {
  let finish: (value: unknown) => void = () => undefined;
  POST.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  const update = show(to);
  expect(
    screen.getByRole("region", { name: "Interrupted move of the plan" }),
  ).toHaveTextContent(
    "Moving the plan was interrupted. Nothing of this project runs until it is finished.",
  );
  await userEvent.click(again());
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(POST).toHaveBeenCalledExactlyOnceWith(
    "/api/projects/{name}/plan/move",
    { params: { path: { name: "demo" } }, body: { to } },
  );
  // While it moves, the daemon says that no move is open.
  update(null);
  expect(again()).toBeDisabled();
  expect(again()).toHaveAccessibleDescription("Moving the plan…");
  finish({ data: undefined, response: new Response() });
  expect(await screen.findByText(done)).toBeVisible();
  expect(screen.queryByRole("region")).toBeNull();
});

it("shows the daemon's message in the bar and can be tried again", async () => {
  POST.mockRejectedValue(
    new DaemonError({
      kind: "api",
      status: 409,
      code: "conflict",
      message: "the remote can't be reached",
      field: null,
      etag: null,
      current: null,
    }),
  );
  show("machine");
  await userEvent.click(again());
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "the remote can't be reached",
  );
  expect(again()).toBeEnabled();
});

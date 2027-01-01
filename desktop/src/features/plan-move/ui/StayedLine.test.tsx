import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { useProject, type ProjectDetail } from "@/entities/project";
import { api, DaemonError } from "@/shared/api";
import { Toaster } from "@/shared/ui";

import { StayedLine } from "..";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn() } };
});

type Handler = (path: string) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
const ok = (data?: unknown) =>
  Promise.resolve({ data, response: new Response() });
const WHY = "the repository had uncommitted changes.";
const MOVE = "Move it into the repository…";
const DISMISS = "Dismiss why the plan is on this machine";

let plan: ProjectDetail["plan"];
let problem: string | null;
const onGone = vi.fn();

function Page() {
  const project = useProject("demo").data;
  return project ? (
    <StayedLine project="demo" plan={project.plan} onGone={onGone} />
  ) : null;
}

async function show() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Page />
      <Toaster />
    </QueryClientProvider>,
  );
  await waitFor(() => {
    expect(GET).toHaveBeenCalled();
  });
  return userEvent.setup();
}

const line = () => screen.findByRole("region", { name: /on this machine/ });
const gone = () =>
  waitFor(() => {
    expect(screen.queryByText(/only on this machine/)).toBeNull();
  });

beforeEach(() => {
  vi.clearAllMocks();
  problem = null;
  plan = { place: "machine", open_move: null, gone: false, stayed: WHY };
  GET.mockImplementation((path) =>
    path.endsWith("/plan/move")
      ? ok({
          to: "repository",
          now: "machine",
          opened: false,
          files: [],
          tickets: 0,
          question: "SpoolHQ commits the plan to main.",
          problem,
        })
      : ok({ name: "demo", plan }),
  );
  POST.mockImplementation((path) => {
    plan = path.endsWith("/dismiss")
      ? { ...plan, stayed: null }
      : { ...plan, place: "repository", stayed: null };
    return ok();
  });
});

it("says why, as information", async () => {
  await show();
  expect(await line()).toHaveTextContent(
    "The plan is only on this machine: the repository had uncommitted changes.",
  );
  expect(screen.queryByRole("alert")).toBeNull();
});

it.each([
  ["nothing to say", { stayed: null }],
  ["an open move", { open_move: "repository" as const }],
  ["a plan that is gone", { gone: true }],
])("is silent with %s", async (_, change) => {
  plan = { ...plan, ...change };
  await show();
  await gone();
  expect(screen.queryByRole("region")).toBeNull();
});

it("shows another reason as plain text", async () => {
  const path = `/home/${"deep/".repeat(60)}x`;
  plan.stayed = `<img src=x> isn't allowed in ${path}`;
  await show();
  expect(await line()).toHaveTextContent(plan.stayed);
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.getByText(/only on this machine/)).toHaveClass("wrap-anywhere");
});

it("is dismissed for good with the keyboard, and gives the focus on", async () => {
  const user = await show();
  await line();
  await user.tab();
  expect(screen.getByRole("button", { name: MOVE })).toHaveFocus();
  await user.tab();
  expect(screen.getByRole("button", { name: DISMISS })).toHaveFocus();
  await user.keyboard("{Enter}");
  await gone();
  expect(POST.mock.calls.map(([path]) => path)).toEqual([
    "/api/projects/{name}/plan/stayed/dismiss",
  ]);
  expect(onGone).toHaveBeenCalledOnce();
});

it("stays with the error when dismissing fails", async () => {
  POST.mockRejectedValue(
    new DaemonError({
      kind: "api",
      status: 500,
      code: "internal",
      message: "disk full",
      field: null,
      etag: null,
      current: null,
    }),
  );
  const user = await show();
  await line();
  await user.click(screen.getByRole("button", { name: DISMISS }));
  expect(await screen.findByRole("alert")).toHaveTextContent("disk full");
  expect(await line()).toHaveTextContent(WHY);
  expect(onGone).not.toHaveBeenCalled();
});

it("moves the plan through the dialog, and is gone", async () => {
  const user = await show();
  await line();
  await user.click(screen.getByRole("button", { name: MOVE }));
  const dialog = within(screen.getByRole("dialog"));
  await dialog.findByText("SpoolHQ commits the plan to main.");
  await user.click(
    dialog.getByRole("button", { name: "Move into the repository" }),
  );
  await gone();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByText("The plan is in the repository")).toBeVisible();
  expect(onGone).toHaveBeenCalledOnce();
});

it("says in the dialog why it can't be moved now", async () => {
  problem = "The repository has uncommitted changes";
  const user = await show();
  await line();
  await user.click(screen.getByRole("button", { name: MOVE }));
  const dialog = within(screen.getByRole("dialog"));
  expect(await dialog.findByRole("alert")).toHaveTextContent(problem);
  await user.click(dialog.getByRole("button", { name: "Cancel" }));
  expect(await line()).toBeVisible();
  expect(screen.getByRole("button", { name: MOVE })).toHaveFocus();
});

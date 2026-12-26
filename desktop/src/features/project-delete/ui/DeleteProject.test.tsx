import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, DaemonError, queryKeys, type Schemas } from "@/shared/api";
import { showToast, Toaster } from "@/shared/ui";

import { DeleteProjectSection, LeftoversNotice } from "..";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn() } };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });
const failure = (message: string) =>
  new DaemonError({
    kind: "api",
    status: 409,
    code: "conflict",
    message,
    field: null,
    etag: null,
    current: null,
  });

const DELETION: Schemas["DeletionView"] = {
  name: "demo",
  workspace: "/w/demo",
  repo: "/code/demo",
  tickets: 12,
  worktrees: 1,
  kept: 2,
  repo_problem: null,
  uncommitted: 3,
  has_remote: true,
  unpushed: 1,
};

let client: QueryClient;

function show(busy: string | null = null) {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(
    [
      {
        path: "/",
        element: (
          <>
            <p>Home</p>
            <LeftoversNotice />
          </>
        ),
      },
      {
        path: "/p/demo",
        element: <DeleteProjectSection project="demo" busy={busy} />,
      },
    ],
    { initialEntries: ["/p/demo"] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
      <Toaster />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

const box = () =>
  screen.findByRole("checkbox", { name: "Also delete the repository folder" });
const button = (name: string) => screen.getByRole("button", { name });

async function open() {
  const user = show();
  await user.click(button("Delete project…"));
  return user;
}

describe("Delete project", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    GET.mockImplementation(() => ok(DELETION));
    POST.mockImplementation(() => ok({ deleted: ["/w/demo"], left: [] }));
  });

  it("is disabled, with the reason, while something works", () => {
    show("Cancel the run first");
    expect(button("Delete project…")).toBeDisabled();
    expect(button("Delete project…")).toHaveAccessibleDescription(
      "Cancel the run first",
    );
  });

  it("shows both folders and keeps the repository by default", async () => {
    const user = await open();
    expect(await box()).not.toBeChecked();
    expect(screen.getByText("/w/demo")).toBeVisible();
    expect(screen.getByText("/code/demo")).toBeVisible();
    expect(screen.getByText(/12 tickets, the run history and/)).toBeVisible();
    expect(screen.queryByText(/uncommitted/)).toBeNull();
    client.setQueryData(queryKeys.tickets("demo"), "old");
    client.setQueryData(queryKeys.tickets("other"), "kept");
    await user.click(button("Delete project"));

    expect(await screen.findByText("Home")).toBeVisible();
    expect(await screen.findByText("Project demo deleted")).toBeVisible();
    expect(POST).toHaveBeenCalledExactlyOnceWith(
      "/api/projects/{name}/delete",
      {
        params: { path: { name: "demo" } },
        body: { delete_repo: false, confirm_name: null },
      },
    );
    // A new project with this name must not start with the old one's tickets.
    await waitFor(() => {
      expect(client.getQueryData(queryKeys.tickets("demo"))).toBeUndefined();
    });
    expect(client.getQueryData(queryKeys.tickets("other"))).toBe("kept");
  });

  it("deletes the repository only after its name is typed", async () => {
    const user = await open();
    await user.click(await box());
    expect(screen.getByText("3 uncommitted or untracked files")).toBeVisible();
    expect(screen.getByText("1 commit that no remote has")).toBeVisible();
    const confirm = () => button("Delete project and repository");
    expect(confirm()).toBeDisabled();
    const name = screen.getByLabelText("Type demo to delete the repository");
    await user.type(name, "dem");
    expect(confirm()).toBeDisabled();
    await user.type(name, "o");
    await user.click(confirm());
    expect(POST.mock.calls[0]?.[1]).toMatchObject({
      body: { delete_repo: true, confirm_name: "demo" },
    });
    expect(
      await screen.findByText("Project demo and its repository deleted"),
    ).toBeVisible();
  });

  it("says how many cancelled runs the repository keeps", async () => {
    await open();
    expect(
      await screen.findByText(
        "2 cancelled or discarded runs kept in it: deleted",
      ),
    ).toBeVisible();
  });

  it("doesn't mention worktrees or kept runs when there are none", async () => {
    GET.mockImplementation(() => ok({ ...DELETION, worktrees: 0, kept: 0 }));
    await open();
    expect(screen.queryByText(/kept in it/)).toBeNull();
    expect(
      await screen.findByText("12 tickets and the run history"),
    ).toBeVisible();
  });

  it("warns when there is no remote", async () => {
    GET.mockImplementation(() =>
      ok({ ...DELETION, has_remote: false, unpushed: null, uncommitted: 0 }),
    );
    const user = await open();
    await user.click(await box());
    expect(screen.getByText(/^No remote/)).toBeVisible();
    expect(screen.queryByText(/uncommitted/)).toBeNull();
  });

  it("says why the repository can't be deleted", async () => {
    GET.mockImplementation(() =>
      ok({ ...DELETION, repo_problem: "Project second uses this folder" }),
    );
    await open();
    expect(await box()).toBeDisabled();
    expect(await box()).toHaveAccessibleDescription(
      "Not possible: Project second uses this folder",
    );
    expect(button("Delete project")).toBeEnabled();
  });

  it("deletes nothing before it knows what, and can ask again", async () => {
    GET.mockImplementationOnce(() => Promise.reject(failure("no answer")));
    const user = await open();
    expect(await screen.findByRole("alert")).toHaveTextContent("no answer");
    expect(button("Delete project")).toBeDisabled();
    await user.click(button("Retry"));
    await box();
    expect(button("Delete project")).toBeEnabled();
  });

  it("stays open with the daemon's reason when it refuses", async () => {
    POST.mockImplementation(() =>
      Promise.reject(failure("Cancel planning first")),
    );
    const user = await open();
    await box();
    await user.click(button("Delete project"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Not deleted: Cancel planning first",
    );
    expect(screen.queryByText("Home")).toBeNull();
    await user.click(button("Keep project"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button("Delete project…")).toHaveFocus();
  });

  it("lists what is left on Home, in place of the toast", async () => {
    POST.mockImplementation(() =>
      ok({ deleted: [], left: ["/w/.demo.0a.deleted/a", "/w/b"] }),
    );
    const user = await open();
    await box();
    act(() => {
      showToast("an earlier test's toast is gone");
    });
    await user.click(button("Delete project"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Project demo deleted, but these are still there:",
    );
    expect(screen.getByText("/w/b")).toBeVisible();
    expect(screen.queryByText("Project demo deleted")).toBeNull();
  });
});

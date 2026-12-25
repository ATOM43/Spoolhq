import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { TicketDetail } from "@/entities/ticket";
import { api, DaemonError } from "@/shared/api";

import { TicketEditForm } from "./TicketEditForm";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn(), PUT: vi.fn() } };
});

type Handler = (path: string, init: { body?: unknown }) => unknown;
const mocked = (method: unknown) => method as ReturnType<typeof vi.fn<Handler>>;
const GET = mocked(api.GET);
const POST = mocked(api.POST);
const PUT = mocked(api.PUT);
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });

const SPEC = {
  screens: [
    { id: "books", route: "/books", status: "existing" },
    { id: "book-detail", route: null, status: "new" },
  ],
  reason: null,
};
const without = (code: string, message: string) => ({
  screens: [],
  reason: { code, message },
});
const ticket = (screens: string[], ui_shell = false) =>
  ({
    id: "T01",
    body: "## Done when\n- [ ] ok\n",
    meta: {
      id: "T01",
      title: "One",
      estimate_h: 1,
      review_required: false,
      screens,
      ui_shell,
    },
  }) as unknown as TicketDetail;

const onDirtyChange = vi.fn<(dirty: boolean) => void>();
const show = (edited: TicketDetail | null = null) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TicketEditForm
        project="demo"
        ticket={edited}
        others={[]}
        onDone={vi.fn()}
        onDirtyChange={onDirtyChange}
      />
    </QueryClientProvider>,
  );
const field = () => screen.findByRole("group", { name: "Screens" });
/** jsdom joins the row's parts without a space. */
const box = (id: string, detail: string) =>
  screen.findByRole("checkbox", { name: `${id}${detail}` });
const save = () =>
  userEvent.click(screen.getByRole("button", { name: "Save" }));

beforeEach(() => {
  vi.clearAllMocks();
  GET.mockImplementation(() => ok(SPEC));
  POST.mockImplementation(() => ok({ id: "T01" }));
  PUT.mockImplementation(() => ok({}));
});

it("sends the screens and the shell that are ticked", async () => {
  show();
  await userEvent.click(await box("books", "/books"));
  expect(onDirtyChange).toHaveBeenLastCalledWith(true);
  await userEvent.click(await box("book-detail", "No route"));
  await userEvent.click(
    await box("App shell", "Header, navigation and layout"),
  );
  await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "New");
  expect(await field()).toHaveAccessibleDescription(
    "The agent gets the UI spec of the screens you tick. A new page isn't listed; describe it in Scope.",
  );
  await save();
  expect(POST.mock.calls[0]?.[1].body).toMatchObject({
    screens: ["books", "book-detail"],
    ui_shell: true,
  });
});

it.each(["none", "off"])("is hidden without a spec (%s)", async (code) => {
  GET.mockImplementation(() => ok(without(code, "No UI spec")));
  show();
  await vi.waitFor(() => {
    expect(screen.queryByRole("group", { name: "Screens" })).toBeNull();
  });
  await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "New");
  await save();
  expect(POST.mock.calls[0]?.[1].body).not.toHaveProperty("screens");
});

it("stays without a spec while the ticket names something", async () => {
  GET.mockImplementation(() => ok(without("none", "No UI spec")));
  show(ticket(["books"], true));
  await userEvent.click(await box("books", "Not in the UI spec"));
  await userEvent.click(
    await box("App shell", "Header, navigation and layout"),
  );
  expect(await field()).toHaveAccessibleDescription("No UI spec");
  await save();
  expect(PUT.mock.calls[0]?.[1].body).toMatchObject({
    meta: { screens: [], ui_shell: false },
  });
});

it("says why the spec can't be read, and offers nothing to tick", async () => {
  const message = "The UI spec can't be read: Shell, line 4: x";
  GET.mockImplementation(() => ok(without("unreadable", message)));
  show();
  expect(await screen.findByText(message)).toBeVisible();
  expect(screen.queryByRole("checkbox", { name: /App shell/ })).toBeNull();
});

it("an old unknown screen stays visible, and a refusal shows on the field", async () => {
  PUT.mockImplementation(() =>
    Promise.reject(
      new DaemonError({
        kind: "api",
        status: 422,
        code: "validation_error",
        message: "'gone' is not a screen",
        field: "meta.screens",
        etag: null,
        current: null,
      }),
    ),
  );
  show(ticket(["gone"]));
  expect(await box("gone", "Not in the UI spec")).toBeChecked();
  await userEvent.click(await box("books", "/books"));
  await save();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "'gone' is not a screen",
  );
  expect(await field()).toHaveAccessibleDescription(/'gone' is not a screen$/);
  await userEvent.click(await box("gone", "Not in the UI spec"));
  expect(screen.queryByRole("alert")).toBeNull();
});

it("loads, and a failed list never blocks saving", async () => {
  let fail: (error: Error) => void = () => undefined;
  GET.mockImplementationOnce(
    () =>
      new Promise((_, reject) => {
        fail = reject;
      }),
  );
  show();
  expect(await screen.findByText("Loading the screens…")).toBeVisible();
  fail(new Error("no answer"));
  expect(
    await screen.findByText(/Couldn't load the screens: no answer/),
  ).toBeVisible();
  await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "New");
  expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await box("books", "/books")).not.toBeChecked();
});

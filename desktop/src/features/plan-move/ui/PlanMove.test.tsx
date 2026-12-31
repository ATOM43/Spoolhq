import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ProjectDetail } from "@/entities/project";
import { api, DaemonError, queryKeys, type Schemas } from "@/shared/api";
import { Toaster } from "@/shared/ui";

import { PlanPlaceSection } from "..";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn() } };
});

type Place = ProjectDetail["plan"]["place"];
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

const QUESTION = "SpoolHQ commits the plan to main: 3 tickets. <b>Exactly</b>.";
const INTO = "Move into the repository…";
const BACK = "Move to this machine…";

let plan: ProjectDetail["plan"];
let branch: string | null;
/** The route's answers, by direction. */
let preview: (to: Place) => unknown;
let client: QueryClient;

const view = (to: Place, more: Partial<Schemas["MoveView"]> = {}) => ({
  to,
  now: to === "machine" ? "repository" : "machine",
  opened: false,
  files: [".spoolhq/project.yaml"],
  tickets: 3,
  question: QUESTION,
  problem: null,
  ...more,
});

function show() {
  client = new QueryClient();
  const result = render(
    <QueryClientProvider client={client}>
      <PlanPlaceSection project="demo" />
      <Toaster />
    </QueryClientProvider>,
  );
  return { user: userEvent.setup(), ...result };
}

const button = (name: string) => screen.getByRole("button", { name });
const dialog = () => screen.getByRole("dialog");
const previews = () =>
  GET.mock.calls.filter(([path]) => path.endsWith("/plan/move")).length;

async function open(name = INTO) {
  const shown = show();
  await screen.findByRole("button", { name });
  await waitFor(() => {
    expect(button(name)).toBeEnabled();
  });
  await shown.user.click(button(name));
  await within(dialog()).findByText(QUESTION);
  return shown;
}

/** A move whose answer the test gives. */
function heldMove() {
  let answer: (error?: DaemonError) => void = () => undefined;
  POST.mockImplementation(
    () =>
      new Promise((resolve, reject) => {
        answer = (error) => {
          if (error) {
            reject(error);
          } else {
            resolve({ data: undefined, response: new Response() });
          }
        };
      }),
  );
  return (error?: DaemonError) => {
    answer(error);
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  plan = { place: "machine", open_move: null, gone: false };
  branch = "main";
  preview = (to) => ok(view(to));
  GET.mockImplementation((path, init) => {
    if (path === "/api/projects/{name}") {
      return ok({ name: "demo", default_branch: branch, plan });
    }
    if (path === "/api/projects/{name}/plan/move") {
      return preview(
        (init as { params: { query: { to: Place } } }).params.query.to,
      );
    }
    throw new Error(`unexpected GET ${path}`);
  });
  POST.mockImplementation((_, init) => {
    plan = { ...plan, place: (init as { body: { to: Place } }).body.to };
    return ok(undefined);
  });
});

describe("Where the plan is", () => {
  it("says it is on this machine", async () => {
    show();
    expect(await screen.findByText("On this machine")).toBeVisible();
    expect(screen.queryByRole("button", { name: BACK })).toBeNull();
    await waitFor(() => {
      expect(button(INTO)).toBeEnabled();
    });
  });

  it.each([
    ["main", false, "In the repository, in .spoolhq/ on main", /^Everyone/],
    // The settings don't load, so the branch isn't known.
    [null, true, "In the repository, in .spoolhq/", /someone moved it out/],
  ])("says it is in the repository (%s)", async (on, gone, place, about) => {
    branch = on;
    plan = { place: "repository", open_move: null, gone };
    show();
    expect(await screen.findByText(place)).toBeVisible();
    expect(screen.getByText(about)).toBeVisible();
    await waitFor(() => {
      expect(button(BACK)).toBeEnabled();
    });
  });

  it("is disabled while it checks, and then with the daemon's reason", async () => {
    let answer: (value: unknown) => void = () => undefined;
    preview = () =>
      new Promise((resolve) => {
        answer = resolve;
      });
    show();
    expect(
      await screen.findByRole("button", { name: INTO }),
    ).toHaveAccessibleDescription("Checking…");
    expect(button(INTO)).toBeDisabled();
    answer({ data: view("repository", { problem: "Cancel the run first" }) });
    await waitFor(() => {
      expect(button(INTO)).toHaveAccessibleDescription("Cancel the run first");
    });
    expect(button(INTO)).toBeDisabled();
  });

  it("shows why the check failed, and checks again", async () => {
    preview = () => Promise.reject(failure("no answer"));
    const { user } = show();
    expect(await screen.findByRole("alert")).toHaveTextContent("no answer");
    expect(button(INTO)).toBeDisabled();
    preview = (to) => ok(view(to));
    await user.click(button("Try again"));
    await waitFor(() => {
      expect(button(INTO)).toBeEnabled();
    });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("checks again when the project changes", async () => {
    show();
    await waitFor(() => {
      expect(button(INTO)).toBeEnabled();
    });
    preview = (to) => ok(view(to, { problem: "Cancel the run first" }));
    await act(() => client.invalidateQueries({ queryKey: queryKeys.projects }));
    await waitFor(() => {
      expect(button(INTO)).toHaveAccessibleDescription("Cancel the run first");
    });
  });

  it("waits for a move that was cut short, without asking the route", async () => {
    plan = { ...plan, open_move: "repository" };
    show();
    expect(
      await screen.findByRole("button", { name: INTO }),
    ).toHaveAccessibleDescription("Finish moving the plan first");
    expect(button(INTO)).toBeDisabled();
    expect(previews()).toBe(0);
  });
});

describe("the dialog", () => {
  it("asks anew, and shows exactly the route's question and file names", async () => {
    const name = '.spoolhq/tickets/<img src=x onerror="alert(1)">.md';
    const { user } = show();
    await waitFor(() => {
      expect(button(INTO)).toBeEnabled();
    });
    preview = (to) => ok(view(to, { files: [name] }));
    const before = previews();
    await user.click(button(INTO));
    expect(await within(dialog()).findByText(name)).toBeVisible();
    expect(within(dialog()).getByText(QUESTION)).toBeVisible();
    expect(document.querySelector("img, b")).toBeNull();
    expect(previews()).toBe(before + 1);
    const list = screen.getByRole("list", { name: "1 file in the commit" });
    expect(list).not.toHaveAttribute("tabindex");
  });

  it("scrolls more than ten files, also with the keyboard", async () => {
    const files = Array.from({ length: 11 }, (_, n) => `f${String(n)}.md`);
    preview = (to) => ok(view(to, { files }));
    await open();
    const list = screen.getByRole("list", { name: "11 files in the commit" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(11);
    expect(list).toHaveClass("overflow-auto");
    expect(list).toHaveAttribute("tabindex", "0");
  });

  it("doesn't move when the route says it can't, or doesn't answer", async () => {
    const { user } = show();
    await waitFor(() => {
      expect(button(INTO)).toBeEnabled();
    });
    preview = () => Promise.reject(failure("no answer"));
    await user.click(button(INTO));
    const inside = within(dialog());
    const go = () =>
      inside.getByRole("button", { name: "Move into the repository" });
    expect(await inside.findByRole("alert")).toHaveTextContent("no answer");
    expect(go()).toBeDisabled();
    preview = (to) => ok(view(to, { problem: "Cancel planning first" }));
    await user.click(inside.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(inside.getByRole("alert")).toHaveTextContent(
        "Cancel planning first",
      );
    });
    expect(go()).toHaveAccessibleDescription("Cancel planning first");
  });

  it("can't be closed while it moves; then a toast, and everything is read again", async () => {
    const finish = heldMove();
    const { user } = await open();
    const reads = vi.spyOn(client, "invalidateQueries");
    const inside = within(dialog());
    await user.click(
      inside.getByRole("button", { name: "Move into the repository" }),
    );
    expect(await inside.findByRole("status")).toHaveTextContent(
      "Moving the plan…",
    );
    for (const name of ["Cancel", "Move into the repository"]) {
      expect(inside.getByRole("button", { name })).toBeDisabled();
      expect(inside.getByRole("button", { name })).toHaveAccessibleDescription(
        "Moving the plan…",
      );
    }
    // What the browser sends on Escape.
    const escape = new Event("cancel", { cancelable: true });
    dialog().dispatchEvent(escape);
    expect(escape.defaultPrevented).toBe(true);
    expect(POST).toHaveBeenCalledExactlyOnceWith(
      "/api/projects/{name}/plan/move",
      { params: { path: { name: "demo" } }, body: { to: "repository" } },
    );

    plan = { ...plan, place: "repository" };
    finish();
    expect(
      await screen.findByText("The plan is in the repository"),
    ).toBeVisible();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(
      screen.getByText("In the repository, in .spoolhq/ on main"),
    ).toBeVisible();
    expect(reads.mock.calls.map(([filters]) => filters?.queryKey)).toEqual([
      queryKeys.projects, // with the project and its confirmation
      queryKeys.tickets("demo"),
      queryKeys.runs("demo"),
      queryKeys.projectSettings("demo"),
      queryKeys.spec("demo"),
    ]);
    const section = screen.getByRole("region", { name: "Where the plan is" });
    expect(section).toHaveFocus();
  });

  it("stays open with the daemon's message, and moves on the second try", async () => {
    plan = { ...plan, place: "repository" };
    POST.mockImplementationOnce(() =>
      Promise.reject(failure("the remote can't be reached")),
    );
    const { user } = await open(BACK);
    const inside = within(dialog());
    await user.click(
      inside.getByRole("button", { name: "Move to this machine" }),
    );
    expect(await inside.findByRole("alert")).toHaveTextContent(
      "the remote can't be reached",
    );
    expect(inside.getByText(QUESTION)).toBeVisible();
    await user.click(inside.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByText("The plan is on this machine"),
    ).toBeVisible();
    expect(POST).toHaveBeenCalledTimes(2);
    expect(POST.mock.calls[1]?.[1]).toMatchObject({ body: { to: "machine" } });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
  });

  it.each([
    [undefined, "The plan is in the repository"],
    ["push refused", "Couldn't move the plan of demo: push refused"],
  ])("a toast says how it ended after leaving (%s)", async (error, text) => {
    const finish = heldMove();
    const { user, unmount } = await open();
    await user.click(
      within(dialog()).getByRole("button", {
        name: "Move into the repository",
      }),
    );
    unmount();
    render(<Toaster />);
    finish(error === undefined ? undefined : failure(error));
    expect(await screen.findByText(text)).toBeVisible();
  });

  it("takes the focus, and gives it back to its button", async () => {
    // The browser moves the focus into a modal <dialog>; jsdom can't.
    const modal = vi.spyOn(HTMLDialogElement.prototype, "showModal");
    const { user } = await open();
    expect(modal).toHaveBeenCalledOnce();
    await user.click(within(dialog()).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button(INTO)).toHaveFocus();
    expect(POST).not.toHaveBeenCalled();
  });
});

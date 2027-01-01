import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, DaemonError, type Schemas } from "@/shared/api";

import type { WorkBlocker } from "../model/blocker";
import { NewWorkDialog } from "./NewWorkDialog";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn(), PUT: vi.fn() } };
});

type Init = {
  body?: Record<string, unknown>;
  params?: { path?: Record<string, string>; query?: Record<string, string> };
};
type Handler = (path: string, init: Init) => unknown;
const mocked = (method: unknown) => method as ReturnType<typeof vi.fn<Handler>>;
const GET = mocked(api.GET);
const POST = mocked(api.POST);
const PUT = mocked(api.PUT);

type Detail = Schemas["FeatureDetailView"];
const ONE = "/api/projects/{name}/features/{feature_id}";
const PNG = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 1, 2]);
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1]);

const ok = (data: unknown, etag = "") =>
  Promise.resolve({
    data,
    response: new Response(null, { headers: { ETag: etag } }),
  });
const refused = (status: number, code: string, message: string, more = {}) =>
  Promise.reject(
    new DaemonError({
      kind: "api",
      status,
      code,
      message,
      field: null,
      etag: null,
      current: null,
      ...more,
    }),
  );
const lost = () =>
  Promise.reject(
    new DaemonError({ kind: "not_running", port: 8765, message: "down" }),
  );

const detail = (id: string, extra: Partial<Detail> = {}): Detail => ({
  id,
  title: "Loan reminders",
  created: "2026-12-30",
  text: "Remind readers.",
  errors: [],
  state: "draft",
  approved: false,
  tickets: [],
  edited: [],
  plan_blocked: null,
  edit_blocked: null,
  discard_blocked: null,
  ...extra,
});

/** What the daemon has. */
let briefs: Detail[];
let images: string[];
let uiSpec: boolean;
let blocked: string | null;
let version: number;
const etag = () => `"v${String(version)}"`;

const onClose = vi.fn();
const onNew = vi.fn();
const onDone = vi.fn();
let blocker: WorkBlocker | null;

function addBrief({ body }: Init) {
  const id = `F${String(briefs.length + 1).padStart(2, "0")}`;
  const made = detail(id, {
    title: String(body?.title).trim(),
    text: String(body?.text),
    plan_blocked: blocked,
  });
  briefs.push(made);
  return ok(made, etag());
}
function addImage({ params }: Init) {
  const name = params?.query?.file_name ?? "";
  if (images.includes(name)) {
    return refused(409, "already_exists", `${name} is there already`);
  }
  images.push(name);
  return ok({ enabled: true, folder: "docs/ui/references", images: [] });
}

beforeEach(() => {
  vi.clearAllMocks();
  briefs = [];
  images = [];
  uiSpec = true;
  blocked = null;
  blocker = null;
  version = 1;
  GET.mockImplementation((path, { params }) => {
    switch (path) {
      case "/api/projects/{name}/features":
        return ok({ features: briefs, invalid: [] });
      case ONE:
        return ok(
          briefs.find((b) => b.id === params?.path?.feature_id),
          etag(),
        );
      case "/api/projects/{name}/ui-references":
        return ok({
          enabled: uiSpec,
          folder: "docs/ui/references",
          images: images.map((name) => ({ name })),
          skipped: [],
        });
    }
    throw new Error(`unexpected GET ${path}`);
  });
  POST.mockImplementation((path, init) =>
    path === "/api/projects/{name}/features"
      ? addBrief(init)
      : ok({ run_id: 1 }),
  );
  PUT.mockImplementation((path, init) => {
    if (path !== ONE) {
      return addImage(init);
    }
    version += 1;
    const now = detail("F01", {
      title: String(init.body?.title),
      text: String(init.body?.text),
    });
    briefs = [now];
    return ok(now, etag());
  });
});

function show(
  feature: string | null = null,
  everything: { blocker: string | null } | null = null,
) {
  function Page() {
    const [open, setOpen] = useState<{ feature: string | null } | null>(null);
    return (
      <>
        <button
          type="button"
          onClick={() => {
            setOpen({ feature });
          }}
        >
          Open it
        </button>
        <NewWorkDialog
          project="demo"
          open={open}
          blockerFor={() => blocker}
          everything={everything}
          onClose={() => {
            setOpen(null);
            onClose();
          }}
          onNew={onNew}
          onDone={() => {
            setOpen(null);
            onDone();
          }}
        />
      </>
    );
  }
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Page />
    </QueryClientProvider>,
  );
  return userEvent.click(screen.getByRole("button", { name: "Open it" }));
}

const button = (name: string) => screen.getByRole("button", { name });
const title = () => screen.findByRole("textbox", { name: "Title" });
const text = () => screen.getByRole("textbox", { name: "What it should do" });
const set = (field: HTMLElement, value: string) =>
  fireEvent.change(field, { target: { value } });
const fill = async () => {
  set(await title(), "Loan reminders");
  set(text(), "Remind readers.");
};
const file = (name: string, bytes: Uint8Array<ArrayBuffer> = PNG, size = 0) => {
  const made = new File([bytes], name);
  if (size > 0) {
    Object.defineProperty(made, "size", { value: size });
  }
  return made;
};
const choose = async (...files: File[]) => {
  await waitFor(() => {
    expect(button("Add screenshots")).toBeEnabled();
  });
  await userEvent.upload(screen.getByLabelText("Screenshots to add"), files, {
    applyAccept: false,
  });
};
const chosen = async () =>
  within(await screen.findByRole("list", { name: "Chosen screenshots" }))
    .getAllByRole("listitem")
    .map((item) => item.firstChild?.textContent);
const why = (name: string) => (reason: string) => {
  expect(button(name)).toBeDisabled();
  expect(button(name)).toHaveAccessibleDescription(reason);
};
const posts = (end: string) =>
  POST.mock.calls.filter(([path]) => path.endsWith(end)).length;
const sentImages = () =>
  PUT.mock.calls
    .filter(([path]) => path.endsWith("/ui-references"))
    .map(([, init]) => [init.params?.query?.file_name, init.body?.view]);

describe("a new feature", () => {
  it("says what it is, and hints at no other kind", async () => {
    await show();
    await title();
    expect(screen.getByText("Feature")).toBeVisible();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByText(/bug/i)).toBeNull();
  });

  it("saves the brief, then each screenshot, then starts the planner", async () => {
    await show();
    await fill();
    await choose(file("list.png"), file("Übersicht (1).JPG", JPEG));
    expect(await chosen()).toEqual(["list.png", "Ubersicht -1.jpg"]);
    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "What list.png shows" }),
      "How it should look",
    );
    await userEvent.click(button("Plan feature"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect(sentImages()).toEqual([
      ["F01-list.png", "target"],
      ["F01-Ubersicht -1.jpg", "current"],
    ]);
    expect(POST).toHaveBeenLastCalledWith(`${ONE}/plan`, {
      params: { path: { name: "demo", feature_id: "F01" } },
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button("Open it")).toHaveFocus();
  });

  it("Save for later plans nothing", async () => {
    await show();
    await fill();
    await userEvent.click(button("Save for later"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect(briefs).toHaveLength(1);
    expect(posts("/plan")).toBe(0);
  });

  it("needs a title and a text within the limits, and counts only close to them", async () => {
    await show();
    set(await title(), "   ");
    set(text(), "x");
    why("Plan feature")("Give it a title first");
    set(await title(), "a".repeat(80));
    expect(button("Save for later")).toBeEnabled();
    expect(screen.getByText("80 of 80 characters")).toBeVisible();
    set(await title(), "😀".repeat(81));
    expect(screen.getByText("At most 80 characters")).toBeVisible();
    why("Save for later")("Shorten the text marked in red first");
    set(await title(), "Short");
    set(text(), "  \n");
    why("Save for later")("Say what it should do first");
    set(text(), "x".repeat(17_999));
    expect(screen.queryByText(/of 20,000/)).toBeNull();
    set(text(), "x".repeat(20_000));
    expect(screen.getByText("20,000 of 20,000 characters")).toBeVisible();
    expect(button("Save for later")).toBeEnabled();
    set(text(), "x".repeat(20_001));
    expect(screen.getByText("At most 20,000 characters")).toBeVisible();
    expect(button("Save for later")).toBeDisabled();
  });

  it("takes pasted and dropped images, and says why others aren't taken", async () => {
    await show();
    await fill();
    await waitFor(() => {
      expect(button("Add screenshots")).toBeEnabled();
    });
    fireEvent.paste(text(), { clipboardData: { files: [file("image.png")] } });
    expect(await chosen()).toEqual(["image.png"]);
    fireEvent.drop(screen.getByRole("form"), {
      dataTransfer: {
        files: [
          file("IMAGE.png"),
          file("big.png", PNG, 5 * 1024 * 1024 + 1),
          file("notes.png", new TextEncoder().encode("hello")),
        ],
      },
    });
    await waitFor(async () => {
      expect(await chosen()).toEqual(["image.png", "IMAGE-2.png"]);
    });
    expect(screen.getByText("Not added: big.png is over 5 MB")).toBeVisible();
    expect(
      screen.getByText("Not added: notes.png isn't a PNG or JPEG image"),
    ).toBeVisible();
    await userEvent.click(button("Remove image.png"));
    expect(await chosen()).toEqual(["IMAGE-2.png"]);
    expect(
      screen.getByText(
        "Screenshots are committed to docs/ui/references in the repository.",
      ),
    ).toBeVisible();
  });

  it("takes no screenshot with the UI spec turned off, and says why", async () => {
    uiSpec = false;
    await show();
    await fill();
    const off =
      "The UI spec is turned off in project.yaml, so no agent would see them";
    await waitFor(() => {
      why("Add screenshots")(off);
    });
    expect(screen.getByText(`${off}.`)).toBeVisible();
    fireEvent.paste(text(), { clipboardData: { files: [file("a.png")] } });
    expect(await screen.findByText(`Not added: ${off}`)).toBeVisible();
    expect(
      screen.queryByRole("list", { name: "Chosen screenshots" }),
    ).toBeNull();
  });

  it("keeps an image of another brief apart from one with its name", async () => {
    images = ["F01-list.png"]; // of a discarded F01
    await show();
    await fill();
    await choose(file("list.png"));
    await chosen();
    await userEvent.click(button("Save for later"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect(images).toEqual(["F01-list.png", "F01-list-2.png"]);
  });
});

describe("when a step fails", () => {
  it("says so, and a retry saves the brief once", async () => {
    POST.mockImplementationOnce(() => refused(409, "conflict", "locked"));
    await show();
    await fill();
    await userEvent.click(button("Save for later"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't save the brief: locked",
    );
    await userEvent.click(button("Save for later"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect(briefs).toHaveLength(1);
  });

  it("finds the brief whose answer got lost instead of making a second", async () => {
    briefs = [detail("F01")]; // the same title, from before
    POST.mockImplementationOnce((_path, init) => {
      void addBrief(init);
      return lost();
    });
    await show();
    await fill();
    await userEvent.click(button("Plan feature"));
    await screen.findByRole("alert");
    set(text(), "Remind them twice.");
    await userEvent.click(button("Plan feature"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect(posts("/features")).toBe(1);
    expect(PUT).toHaveBeenCalledWith(
      ONE,
      expect.objectContaining({
        body: { title: "Loan reminders", text: "Remind them twice." },
      }),
    );
    expect(POST).toHaveBeenLastCalledWith(
      `${ONE}/plan`,
      expect.objectContaining({
        params: { path: { name: "demo", feature_id: "F02" } },
      }),
    );
  });

  it.each(["refused", "lost"])(
    "goes on at the second of three screenshots (%s)",
    async (how) => {
      await show();
      await fill();
      await choose(file("a.png"), file("b.png"), file("c.png"));
      await chosen();
      PUT.mockImplementationOnce((_path, init) => addImage(init));
      PUT.mockImplementationOnce((_path, init) => {
        if (how === "lost") {
          void addImage(init); // it arrived, only the answer didn't
          return lost();
        }
        return refused(422, "validation_error", "the repository is locked");
      });
      await userEvent.click(button("Plan feature"));
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "F01 is saved, but the screenshot b.png wasn't added",
      );
      expect(posts("/plan")).toBe(0);
      expect(screen.getAllByText("Added")).toHaveLength(1);
      expect(screen.queryByRole("button", { name: "Remove a.png" })).toBeNull();

      await userEvent.click(button("Plan feature"));
      await waitFor(() => {
        expect(onDone).toHaveBeenCalled();
      });
      expect(images).toEqual(["F01-a.png", "F01-b.png", "F01-c.png"]);
      expect(posts("/features")).toBe(1);
      expect(posts("/plan")).toBe(1);
    },
  );

  it("keeps what is saved when the planner doesn't start", async () => {
    await show();
    await fill();
    await choose(file("a.png"));
    await chosen();
    POST.mockImplementationOnce((_path, init) => addBrief(init));
    POST.mockImplementationOnce(() =>
      refused(409, "conflict", "a plan is being generated"),
    );
    await userEvent.click(button("Plan feature"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "F01 is saved, but the planner didn't start: a plan is being generated",
    );
    expect(button("Close")).toBeEnabled();
    await userEvent.click(button("Plan feature"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect([posts("/features"), images.length]).toEqual([1, 1]);
  });

  it("after saving, the daemon's reason counts", async () => {
    blocked = "Generate the first plan from CONTEXT.md";
    await show();
    await fill();
    await choose(file("a.png"));
    await chosen();
    PUT.mockImplementationOnce(() => refused(409, "conflict", "locked"));
    await userEvent.click(button("Plan feature"));
    await screen.findByRole("alert");
    await waitFor(() => {
      why("Plan feature")("Generate the first plan from CONTEXT.md");
    });
    expect(button("Save for later")).toBeEnabled();
  });
});

describe("when it can't be planned now", () => {
  it("says why with the way there, and Save for later works", async () => {
    const go = vi.fn();
    blocker = { reason: "Planner is running", link: "Show the tickets", go };
    await show();
    await fill();
    why("Plan feature")("Planner is running");
    await userEvent.click(button("Show the tickets"));
    expect(go).not.toHaveBeenCalled(); // something was typed
    await userEvent.click(button("Keep going"));
    await userEvent.click(button("Save for later"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect(briefs).toHaveLength(1);
  });

  it("goes there at once when nothing was typed", async () => {
    const go = vi.fn();
    blocker = { reason: "Wait", link: "Open Spec", go };
    await show();
    await title();
    await userEvent.click(button("Open Spec"));
    expect(go).toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("closing", () => {
  it.each(["Cancel", "Escape"])(
    "%s asks when something was typed",
    async (by) => {
      const close = () =>
        by === "Cancel"
          ? userEvent.click(button("Cancel"))
          : userEvent.keyboard("{Escape}");
      await show();
      await userEvent.type(await title(), "L");
      await close();
      expect(onClose).not.toHaveBeenCalled();
      await userEvent.click(button("Keep going"));
      expect(await title()).toHaveValue("L");
      await userEvent.click(await title());
      await close();
      await userEvent.click(button("Discard changes"));
      expect(onClose).toHaveBeenCalled();
      expect(button("Open it")).toHaveFocus();
    },
  );

  it("doesn't ask when nothing was typed", async () => {
    await show();
    await title();
    await userEvent.click(button("Cancel"));
    expect(onClose).toHaveBeenCalled();
  });
});

describe("the plan of everything", () => {
  it("is offered only where it may be made", async () => {
    await show();
    await title();
    expect(screen.queryByText(/Plan everything/)).toBeNull();
  });

  it("starts the plan of the whole product", async () => {
    await show(null, { blocker: null });
    await title();
    await userEvent.click(button("Plan everything in CONTEXT.md instead"));
    expect(POST).toHaveBeenCalledWith(
      "/api/projects/{name}/plan/generate",
      expect.anything(),
    );
    expect(onDone).toHaveBeenCalled();
  });

  it("says why it can't start", async () => {
    await show(null, { blocker: "Write at least an objective first" });
    await title();
    why("Plan everything in CONTEXT.md instead")(
      "Write at least an objective first",
    );
  });
});

describe("a saved brief", () => {
  it("opens with its text; Save sends it with the ETag", async () => {
    briefs = [detail("F01", { tickets: ["T03"] })];
    await show("F01");
    expect(await title()).toHaveValue("Loan reminders");
    expect(text()).toHaveValue("Remind readers.");
    expect(screen.queryByRole("button", { name: "Plan feature" })).toBeNull();
    why("Save")("Nothing changed yet");
    set(text(), "Other text.");
    await userEvent.click(button("Save"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect(PUT).toHaveBeenCalledWith(ONE, {
      params: {
        path: { name: "demo", feature_id: "F01" },
        header: { "if-match": '"v1"' },
      },
      body: { title: "Loan reminders", text: "Other text." },
    });
  });

  const changeMeanwhile = async () => {
    briefs = [detail("F01")];
    await show("F01");
    set(await title(), "Mine");
    PUT.mockImplementationOnce(() =>
      refused(412, "edit_conflict", "changed", {
        etag: '"disk"',
        current: detail("F01", { title: "Theirs", text: "Their text." }),
      }),
    );
    await userEvent.click(button("Save for later"));
    expect(await screen.findByText("F01 changed on disk")).toBeVisible();
  };

  it("Reload takes the text on disk", async () => {
    await changeMeanwhile();
    await userEvent.click(button("Reload"));
    expect(await title()).toHaveValue("Theirs");
    expect(text()).toHaveValue("Their text.");
    expect(PUT).toHaveBeenCalledTimes(1);
  });

  it("Keep mine saves over it", async () => {
    await changeMeanwhile();
    await userEvent.click(button("Keep mine"));
    await waitFor(() => {
      expect(onDone).toHaveBeenCalled();
    });
    expect(PUT).toHaveBeenLastCalledWith(ONE, {
      params: {
        path: { name: "demo", feature_id: "F01" },
        header: { "if-match": '"disk"' },
      },
      body: { title: "Mine", text: "Remind readers." },
    });
  });

  it("is read-only once approved, and its text loads and runs nothing", async () => {
    const word = "x".repeat(300);
    briefs = [
      detail("F01", {
        approved: true,
        state: "open",
        edit_blocked: "F01 is approved. Describe the change as a new feature",
        text: `<script>bad()</script>\n\n[link](https://x.test/a)\n\n![shot](https://x.test/i.png)\n\n${word}`,
      }),
    ];
    await show("F01");
    const brief = await screen.findByRole("region", { name: "Brief" });
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(brief).toHaveTextContent("<script>bad()</script>");
    expect(brief).toHaveTextContent("[Image: shot, https://x.test/i.png]");
    expect(brief.querySelector("img, script")).toBeNull();
    expect(brief).toHaveClass("break-words");
    const link = within(brief).getByRole("link", { name: "link" });
    expect(fireEvent.click(link)).toBe(false); // it goes nowhere
    expect(screen.getByText(/F01 is approved/)).toBeVisible();
    await userEvent.click(button("Describe a change as a new feature"));
    expect(onNew).toHaveBeenCalled();
  });

  it("shows the errors of one that can't be read", async () => {
    briefs = [
      detail("F01", {
        title: null,
        text: null,
        errors: ["not UTF-8 text"],
        edit_blocked: "not UTF-8 text",
      }),
    ];
    await show("F01");
    expect((await screen.findAllByText("not UTF-8 text"))[0]).toBeVisible();
  });

  it("says when it can't be loaded", async () => {
    briefs = [detail("F01")];
    GET.mockImplementation((path) =>
      path === ONE ? refused(404, "not_found", "no feature F01") : ok({}),
    );
    await show("F01");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load F01: no feature F01",
    );
  });
});

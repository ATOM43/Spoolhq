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

import type { ProjectDetail } from "@/entities/project";
import { api, DaemonError, type Schemas } from "@/shared/api";

import { AUTOSAVE_MS } from "../model/autosave";
import { MAX_IMAGE_BYTES } from "@/entities/plan";
import { SpecTab, type SpecPart } from "./SpecTab";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return {
    ...actual,
    api: { GET: vi.fn(), PUT: vi.fn(), POST: vi.fn(), DELETE: vi.fn() },
  };
});

interface Init {
  params: { query?: { file_name: string }; header?: unknown };
  querySerializer?: () => string;
  body?: Record<string, unknown>;
}
type Handler = (path: string, init: Init) => unknown;
const mocked = (method: unknown) => method as ReturnType<typeof vi.fn<Handler>>;
const GET = mocked(api.GET);
const PUT = mocked(api.PUT);
const POST = mocked(api.POST);
const DELETE = mocked(api.DELETE);

const TEXT = "/api/projects/{name}/plan/ui-spec/text";
const REFS = "/api/projects/{name}/ui-references";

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

const PROJECT = {
  name: "demo",
  total: 0,
  idle: null,
  has_spec: true,
  plan: { place: "machine", open_move: null, gone: false },
} as unknown as ProjectDetail;

const IMAGE: Schemas["UiReferenceView"] = {
  name: "home.png",
  size: 2048,
  committed: true,
  note: "Start",
  view: null,
  problem: null,
};

let refs: Schemas["UiReferences"];
let text: () => unknown;
let problems: { line: number; message: string }[];
let planState: string;
let client: QueryClient;

const NOTHING = () => undefined; // stable, as the page's
function Tab({ start }: { start: SpecPart }) {
  const [part, setPart] = useState<SpecPart>(start);
  return (
    <SpecTab
      project={PROJECT}
      part={part}
      onPart={setPart}
      onViewPlan={vi.fn()}
      onNewWork={vi.fn()}
      blockerFor={() => null}
      onBlockers={NOTHING}
    />
  );
}

function show(start: SpecPart = "ui") {
  client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <Tab start={start} />
    </QueryClientProvider>,
  );
}

const source = () => screen.findByLabelText("UI.md source");
const png = (name: string, size = 8) => new File([new Uint8Array(size)], name);
const pick = async (...files: File[]) => {
  await userEvent.upload(await screen.findByLabelText("Images to add"), files);
};

beforeEach(() => {
  vi.clearAllMocks();
  refs = {
    enabled: true,
    folder: "docs/ui/references",
    images: [],
    skipped: [],
  };
  text = () => ok({ content: "# UI spec", read_only: null }, '"u1"');
  problems = [];
  planState = "draft";
  GET.mockImplementation((path) => {
    switch (path) {
      case REFS:
        return ok(refs);
      case TEXT:
        return text();
      case "/api/projects/{name}/plan/ui-spec":
        return ok({ problems });
      case "/api/projects/{name}/plan":
        return ok({ state: planState, run: null, generated_at: "2026-12-25" });
      case "/api/agents":
        return ok({
          backends: [],
          graphify: { state: "unavailable", version: null, size: null },
        });
      case "/api/settings":
        return ok({ secrets: {} });
      case "/api/projects/{name}/context":
        return ok({
          state: "confirmed",
          offered: false,
          unconfirmed: [],
          shortened: [],
          left_out: [],
          job: null,
        });
      case "/api/projects/{name}":
        return ok(PROJECT);
      default:
        return ok({ content: "# Task" }, '"e1"');
    }
  });
  PUT.mockImplementation(() => ok({}, '"u2"'));
  POST.mockImplementation(() => ok(refs));
  DELETE.mockImplementation(() => ok(refs));
});

describe("the switch", () => {
  it("shows the task first and keeps its unsaved text while UI is open", async () => {
    show("task");
    const task = await screen.findByLabelText("CONTEXT.md source");
    expect(GET).not.toHaveBeenCalledWith(REFS, expect.anything());
    fireEvent.change(task, { target: { value: "Mine" } });
    await userEvent.click(screen.getByRole("button", { name: "UI" }));
    await source();
    await userEvent.click(screen.getByRole("button", { name: "Task" }));
    expect(screen.getByLabelText("CONTEXT.md source")).toHaveValue("Mine");
  });

  it("only says so when the UI spec is turned off", async () => {
    refs.enabled = false;
    show();
    expect(
      await screen.findByText("The UI spec is turned off in project.yaml"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Images")).toBeNull();
  });
});

describe("the images", () => {
  it("says what they are for when there are none", async () => {
    show();
    expect(screen.getByText("Loading the images…")).toBeInTheDocument();
    expect(
      await screen.findByText(
        "Add screenshots or sketches of the screens you want. They're optional.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Images are committed to the repository."),
    ).toBeInTheDocument();
  });

  it("offers Retry when they can't be loaded", async () => {
    const answer = GET.getMockImplementation() as Handler;
    let failed = false;
    GET.mockImplementation((path, init) => {
      if (path === REFS && !failed) {
        failed = true;
        return refused(409, "conflict", "no git");
      }
      return answer(path, init);
    });
    show();
    const alert = await screen.findByText("Couldn't load the images: no git");
    await userEvent.click(
      within(alert.parentElement as HTMLElement).getByRole("button", {
        name: "Retry",
      }),
    );
    expect(await screen.findByText("No images")).toBeInTheDocument();
  });

  it("lists each with its size and state, as plain text", async () => {
    refs.images = [
      IMAGE,
      {
        ...IMAGE,
        name: "<b>x</b>.png",
        size: 3 * 1024 * 1024,
        committed: false,
        problem: "not a PNG or JPEG",
      },
    ];
    refs.skipped = [{ name: "notes.md", reason: "not a PNG or JPEG" }];
    show();
    const [first, second] = within(
      await screen.findByRole("list", { name: "Reference images" }),
    ).getAllByRole("listitem");
    expect(first).toHaveTextContent(/home\.png2 KBCommitted/);
    expect(second).toHaveTextContent(/<b>x<\/b>\.png3\.0 MBNot committed yet/);
    expect(second).toHaveTextContent(/can't start with this file: not a PNG/);
    expect(screen.getByRole("list", { name: "Skipped files" })).toBeVisible();
    expect(document.querySelector("img")).toBeNull();
  });

  it("adds files one by one, and one that fails stops no other", async () => {
    PUT.mockImplementationOnce(() =>
      refused(409, "already_exists", "a.png is there already"),
    );
    show();
    await pick(
      png("a.png"),
      png("My b (1).png"),
      png("c.png", MAX_IMAGE_BYTES + 1),
    );
    const list = await screen.findByRole("list", { name: "Adding images" });
    await waitFor(() => {
      expect(
        within(list)
          .getAllByRole("status")
          .map((s) => s.textContent),
      ).toEqual(["Not added", "Added", "Not added"]);
    });
    expect(within(list).getByText("a.png is there already")).toBeVisible();
    expect(within(list).getByText("the image is over 5 MB")).toBeVisible();
    expect(PUT).toHaveBeenCalledTimes(2);
    const [path, init] = PUT.mock.calls[1] ?? [];
    expect(path).toBe(REFS);
    expect(init?.querySerializer?.()).toBe("file_name=My%20b%20%281%29.png");
    expect(init?.body).toEqual({ content: "AAAAAAAAAAA=", replace: false });

    await userEvent.click(
      within(list).getByRole("button", { name: "Replace" }),
    );
    await waitFor(() => {
      expect(within(list).getAllByText("Added")).toHaveLength(2);
    });
    expect(PUT.mock.calls[2]?.[1].body).toMatchObject({ replace: true });
    await userEvent.click(
      within(list).getByRole("button", { name: "Dismiss" }),
    );
    expect(within(list).queryByText("c.png")).toBeNull();
  });

  it("takes files dropped on the list", async () => {
    show();
    fireEvent.drop(await screen.findByRole("region", { name: "Images" }), {
      dataTransfer: { files: [png("a.png")] },
    });
    expect(await screen.findByText("Added")).toBeInTheDocument();
  });

  it("saves what it shows and how the app looks in it", async () => {
    refs.images = [IMAGE];
    show();
    const note = await screen.findByLabelText("What it shows");
    await userEvent.click(note);
    await userEvent.tab(); // unchanged: nothing to save
    expect(POST).not.toHaveBeenCalled();
    POST.mockImplementationOnce(() => {
      refs.images = [{ ...IMAGE, note: "The list" }];
      return ok(refs);
    });
    await userEvent.clear(note);
    await userEvent.type(note, "The list{Enter}");
    expect(POST.mock.calls[0]?.[1].body).toEqual({ note: "The list" });
    const row = screen.getByRole("listitem", { name: "home.png" });
    expect(await within(row).findByText("Saved")).toBeInTheDocument();

    POST.mockImplementationOnce(() => refused(409, "conflict", "disk full"));
    await userEvent.selectOptions(
      screen.getByLabelText("Now or planned"),
      "How it should look",
    );
    expect(POST.mock.lastCall?.[1].body).toEqual({ view: "target" });
    expect(
      await screen.findByText("Couldn't save: disk full"),
    ).toBeInTheDocument();
  });

  it("asks before it removes one", async () => {
    refs.images = [IMAGE];
    show();
    const remove = await screen.findByRole("button", {
      name: "Remove home.png",
    });
    await userEvent.click(remove);
    await userEvent.click(screen.getByRole("button", { name: "Keep going" }));
    expect(DELETE).not.toHaveBeenCalled();
    DELETE.mockImplementationOnce(() => refused(409, "conflict", "dirty"));
    await userEvent.click(remove);
    await userEvent.click(screen.getByRole("button", { name: "Remove image" }));
    expect(
      await screen.findByText("Couldn't remove it: dirty"),
    ).toBeInTheDocument();
  });
});

describe("the UI spec", () => {
  const edit = async (value: string) => {
    fireEvent.change(await source(), { target: { value } });
    fireEvent.keyDown(await source(), { key: "s", ctrlKey: true });
  };

  it("points to the plan when there is none, and offers Retry on an error", async () => {
    text = () => refused(404, "not_found", "'demo' has no UI spec yet");
    show();
    expect(
      await screen.findByText(
        "Generate a plan first; SpoolHQ writes it before the tickets",
      ),
    ).toBeInTheDocument();
    text = () => refused(409, "conflict", "no disk");
    await client.invalidateQueries();
    expect(
      await screen.findByText("Couldn't load the UI spec: no disk"),
    ).toBeInTheDocument();
  });

  it("saves with If-Match, then reads the errors again", async () => {
    show();
    expect(await screen.findByText("No errors")).toBeInTheDocument();
    expect(screen.queryByText(/The tickets don't change/)).toBeNull();
    problems = [
      { line: 3, message: "there is no Shell" },
      { line: 4, message: "Shell, line 4: status is odd" },
    ];
    text = () => ok({ content: "# UI", read_only: null }, '"u2"');
    fireEvent.change(await source(), { target: { value: "# UI" } });
    await new Promise((resolve) => setTimeout(resolve, AUTOSAVE_MS + 100));
    expect(PUT).toHaveBeenCalledExactlyOnceWith(TEXT, {
      params: { path: { name: "demo" }, header: { "if-match": '"u1"' } },
      body: { content: "# UI" },
    });
    expect(
      await screen.findByText("Line 3: there is no Shell"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Shell, line 4: status is odd"),
    ).toBeInTheDocument();
    expect(screen.getByText(/The tickets don't change/)).toBeInTheDocument();
    expect(await source()).toHaveValue("# UI");
  });

  it("shows no hint about tickets without a waiting draft", async () => {
    planState = "none";
    show();
    await edit("# UI");
    await waitFor(() => {
      expect(PUT).toHaveBeenCalled();
    });
    expect(screen.queryByText(/The tickets don't change/)).toBeNull();
  });

  it("shows a conflict and takes the version on disk", async () => {
    PUT.mockImplementationOnce(() =>
      refused(412, "edit_conflict", "changed", {
        etag: '"u9"',
        current: { content: "theirs" },
      }),
    );
    show();
    await edit("mine");
    expect(await screen.findByText("UI.md changed on disk")).toBeVisible();
    text = () => ok({ content: "theirs", read_only: null }, '"u9"');
    await userEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(await source()).toHaveValue("theirs");
  });

  it("is read-only with the reason", async () => {
    const reason = "The UI spec is approved. To change it, generate a new plan";
    text = () => ok({ content: "# UI spec", read_only: reason }, '"u1"');
    show();
    expect(
      await screen.findByText(reason, { selector: ":not([hidden])" }),
    ).toBeVisible();
    expect(await source()).toHaveAttribute("readonly");
    expect(await source()).toHaveAccessibleDescription(reason);
    expect(screen.getByText("Read-only")).toBeInTheDocument();
  });

  it("takes a new version from a design run, but never over unsaved text", async () => {
    show();
    await source();
    text = () => ok({ content: "# Second", read_only: null }, '"u3"');
    await client.invalidateQueries();
    await waitFor(async () => {
      expect(await source()).toHaveValue("# Second");
    });
    fireEvent.change(await source(), { target: { value: "mine" } });
    text = () => ok({ content: "# Third", read_only: null }, '"u4"');
    await client.invalidateQueries();
    expect(await source()).toHaveValue("mine");
  });

  it("says why when a save is refused, and turns read-only", async () => {
    PUT.mockImplementationOnce(() => refused(409, "conflict", "Planning runs"));
    show();
    await source();
    text = () =>
      ok({ content: "# UI spec", read_only: "Planning runs" }, '"u1"');
    await edit("mine");
    expect(
      await screen.findByText(/Couldn't save: Planning runs/),
    ).toBeInTheDocument();
    await waitFor(async () => {
      expect(await source()).toHaveAttribute("readonly");
    });
    expect(await source()).toHaveValue("mine");
  });
});

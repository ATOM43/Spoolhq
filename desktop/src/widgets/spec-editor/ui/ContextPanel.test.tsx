import {
  focusManager,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect, useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  ContextView,
  DescribeJob,
  ProjectDetail,
} from "@/entities/project";
import { api, DaemonError, queryKeys } from "@/shared/api";
import { Toaster } from "@/shared/ui";

import { SpecTab, type SpecPart } from "..";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), PUT: vi.fn(), POST: vi.fn() } };
});

interface Init {
  params: { header?: { "if-match": string } };
  body?: { content?: string; replace?: boolean; etag?: string };
}
type Handler = (path: string, init: Init) => unknown;
const mocked = (method: unknown) => method as ReturnType<typeof vi.fn<Handler>>;
const GET = mocked(api.GET);
const PUT = mocked(api.PUT);
const POST = mocked(api.POST);

const P = "/api/projects/{name}";
const OFFER =
  "SpoolHQ can describe what this project does today, from its code. Nothing in it is run or changed.";
const DRAFTED = "Drafted from the code. Read it, correct it, then confirm.";
const OWN = "This text isn't confirmed yet. It is only on this machine.";
const WRITING = "SpoolHQ is writing this text";
const CANCELLED = "Cancelled, nothing was changed";
const UNSAVED = "Save the spec first: press Ctrl+S or wait a second";
const TEXT = "# demo\n\nAn app that greets.";
const EVIL = "<img src=x onerror=alert(1)> **bold** [x](javascript:1)";

const JOB: DescribeJob = {
  run_id: 1,
  state: "running",
  step: "graphify",
  started_at: "",
  error: null,
  kept: false,
  skipped: [],
  notes: [],
};
const VIEW: ContextView = {
  state: "missing",
  offered: true,
  described: false,
  edited: false,
  commit: null,
  unconfirmed: [],
  shortened: [],
  left_out: [],
  commits_to: null,
  pushes: false,
  planner_backend: "claude-code-cli",
  planner_model: "some-model",
  etag: "",
  job: null,
};
const PROJECT = {
  name: "demo",
  total: 0,
  idle: null,
  has_spec: false,
  first_plan: true,
  plan: { place: "machine", open_move: null, gone: false },
  context: { state: "missing", offered: true, described: false },
} as unknown as ProjectDetail;

/** What the daemon has; a test changes it, and `poll` reads it again. */
let content: string;
let version: number;
let view: ContextView;
let down: boolean;
let agentsProblem: string | null;
let client: QueryClient;
const etag = () => `"e${String(version)}"`;

const apiError = (status: number, message: string, more = {}) =>
  new DaemonError({
    kind: "api",
    status,
    code: "conflict",
    message,
    field: null,
    etag: null,
    current: null,
    ...more,
  });
const changedOnDisk = () =>
  apiError(412, "changed", { etag: etag(), current: { content } });
const ok = (data: unknown, tag = "") =>
  Promise.resolve({
    data,
    response: new Response(null, { headers: { ETag: tag } }),
  });

/** The daemon's draft arrives: text, mark and job at once. */
function drafted(more: Partial<ContextView> = {}, job = {}) {
  content = TEXT;
  version += 1;
  view = {
    ...view,
    state: "unconfirmed",
    described: true,
    edited: false,
    ...more,
    job: { ...JOB, state: "succeeded", step: "read", ...view.job, ...job },
  };
  if (view.job) {
    view.job.state = "succeeded";
  }
}
function running(more: Partial<DescribeJob> = {}) {
  const started_at = new Date().toISOString();
  view = { ...view, job: { ...JOB, started_at, ...more } };
}

beforeEach(() => {
  vi.clearAllMocks();
  content = "";
  version = 1;
  view = { ...VIEW };
  down = false;
  agentsProblem = null;
  GET.mockImplementation((path) => {
    if (down) {
      return Promise.reject(
        new DaemonError({ kind: "not_running", port: 1, message: "" }),
      );
    }
    switch (path) {
      case `${P}/context`:
        return ok({ ...view, etag: etag() });
      case `${P}/spec`:
        return ok({ content }, etag());
      case `${P}/plan`:
        return ok({ state: "none", run: null });
      case "/api/agents":
        return ok({
          backends: [
            { name: "claude-code-cli", installed: true, logged_in: true },
          ],
        });
      case "/api/settings":
        return ok({ secrets: {} });
      case P:
        return ok({ ...PROJECT, agents_problem: agentsProblem });
      default:
        return ok({ enabled: false, images: [], skipped: [], problems: [] });
    }
  });
  PUT.mockImplementation((_, init) => {
    if (init.params.header?.["if-match"] !== etag()) {
      return Promise.reject(changedOnDisk());
    }
    content = init.body?.content ?? "";
    version += 1;
    view =
      content.trim() === ""
        ? { ...VIEW, job: view.job }
        : { ...view, state: "unconfirmed", edited: true };
    return ok({}, etag());
  });
  POST.mockImplementation((path, init) => {
    if (path.endsWith("/draft")) {
      running({ run_id: (view.job?.run_id ?? 0) + 1 });
      return ok(view.job);
    }
    if (path.endsWith("/cancel")) {
      if (view.job) {
        view = { ...view, job: { ...view.job, state: "cancelled" } };
      }
      return ok(view.job);
    }
    if (init.body?.etag !== etag()) {
      return Promise.reject(changedOnDisk());
    }
    view = {
      ...view,
      state: "confirmed",
      offered: false,
      edited: false,
      unconfirmed: [],
      shortened: [],
      left_out: [],
      commits_to: null,
      pushes: false,
    };
    return ok({ ...view, etag: etag() });
  });
});

const tab: { show: (active: boolean) => void } = { show: vi.fn() };
const NOTHING = () => undefined; // stable, as the page's
function Tab() {
  const [part, setPart] = useState<SpecPart>("task");
  const [active, setActive] = useState(true);
  useEffect(() => {
    tab.show = setActive;
  }, []);
  return (
    <SpecTab
      project={PROJECT}
      active={active}
      part={part}
      onPart={setPart}
      onViewPlan={vi.fn()}
      onNewWork={vi.fn()}
      blockerFor={() => null}
      onBlockers={NOTHING}
    />
  );
}

function show() {
  client = new QueryClient();
  const shown = render(
    <QueryClientProvider client={client}>
      <Tab />
      <Toaster />
    </QueryClientProvider>,
  );
  return { user: userEvent.setup(), ...shown };
}

/** The daemon changed something: read it now instead of in 2 s. */
const poll = () =>
  act(async () => {
    await client.invalidateQueries({ queryKey: queryKeys.context("demo") });
    await new Promise((resolve) => setTimeout(resolve, 20)); // until it is shown
  });
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const find = (name: string | RegExp) => screen.findByRole("button", { name });
const source = () => screen.findByLabelText("CONTEXT.md source");
const panel = () =>
  screen.getByRole("group", { name: "Description of the project" });
const said = () => within(panel()).getAllByRole("status")[0]?.textContent;
const posts = (end: string) =>
  POST.mock.calls
    .filter(([path]) => path.endsWith(end))
    .map(([, init]) => init.body);
const reads = (path: string) =>
  GET.mock.calls.filter(([read]) => read === path).length;
const steps = () =>
  within(screen.getByRole("list", { name: "Steps" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);

describe("the offer", () => {
  it("says what it does and with which model", async () => {
    const { user } = show();
    expect(await screen.findByText(OFFER)).toBeVisible();
    expect(screen.getByText(/Uses the planner's model/)).toHaveTextContent(
      "Uses the planner's modelClaude Code · some-model",
    );
    await user.click(button("Describe it from the code"));
    expect(posts("/draft")).toEqual([{ replace: false }]);
    expect(await screen.findByText(WRITING, { selector: "p" })).toBeVisible();
    expect(screen.queryByText(OFFER)).toBeNull();
  });

  it("is off with the reason when the planner can't start, not for another role", async () => {
    agentsProblem = "the planner can't run: not logged in";
    const { unmount } = show();
    await waitFor(() => {
      expect(button("Describe it from the code")).toBeDisabled();
    });
    expect(button("Describe it from the code")).toHaveAccessibleDescription(
      "The planner can't run: not logged in",
    );
    expect(button("Write it myself")).toBeEnabled();
    unmount();

    agentsProblem = "the reviewer can't run: not logged in";
    show();
    await find("Describe it from the code");
    await waitFor(() => {
      expect(button("Generate plan")).toBeDisabled();
    });
    expect(button("Describe it from the code")).toBeEnabled();
  });

  it("closes for writing, and is back when the tab is opened again", async () => {
    const { user } = show();
    await user.click(await find("Write it myself"));
    expect(await source()).toHaveFocus();
    expect(screen.queryByText(OFFER)).toBeNull();
    const before = reads(`${P}/context`);
    act(() => {
      tab.show(false);
    });
    act(() => {
      tab.show(true);
    });
    expect(await screen.findByText(OFFER)).toBeVisible();
    await waitFor(() => {
      expect(reads(`${P}/context`)).toBe(before + 1);
    });
  });

  it("shows the source for writing when only the preview is open", async () => {
    const { user } = show();
    await user.click(await find("Preview"));
    await user.click(button("Write it myself"));
    expect(await source()).toHaveFocus();
  });

  it("also shows over the starter text, until something is typed", async () => {
    content = "# demo\n\nWrite here.";
    const { user } = show();
    expect(await screen.findByText(OFFER)).toBeVisible();
    await user.type(await source(), "!");
    expect(screen.queryByText(OFFER)).toBeNull();
  });

  it("says why it couldn't start", async () => {
    POST.mockImplementation(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
      throw apiError(409, "T07 runs");
    });
    const { user } = show();
    await user.click(await find("Describe it from the code"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't start: T07 runs",
    );
    expect(button("Describe it from the code")).toBeEnabled();
    expect(panel()).toHaveFocus();
  });

  it.each([
    ["a new or template project", { offered: false }, ""],
    [
      "a confirmed text",
      { offered: false, state: "confirmed", described: true },
      TEXT,
    ],
  ] as const)("shows nothing for %s", async (_, more, text) => {
    content = text;
    view = { ...view, ...more };
    show();
    await source();
    await waitFor(() => {
      expect(panel()).toBeInTheDocument();
    });
    expect(panel()).toHaveTextContent(/^$/);
    expect(within(panel()).queryAllByRole("button")).toEqual([]);
  });
});

describe("while it works", () => {
  it("shows a job that already runs, its steps, and locks the editor", async () => {
    running({ step: "code_map" });
    view.job = {
      ...JOB,
      step: "code_map",
      started_at: new Date(Date.now() - 65_000).toISOString(),
    };
    show();
    expect(await screen.findByText(WRITING, { selector: "p" })).toBeVisible();
    expect(steps()).toEqual([
      "Getting GraphifyDone",
      "Mapping the codeRunning",
      "Reading the projectWaiting",
    ]);
    expect(panel()).toHaveTextContent(/1m [5-9]s/);
    expect(said()).toBe("Step 2 of 3: Mapping the code");
    expect(await source()).toHaveAttribute("readonly");
    expect(await source()).toHaveAccessibleDescription(WRITING);
    for (const name of ["Generate plan", "Import .md"]) {
      expect(button(name)).toBeDisabled();
      expect(button(name)).toHaveAccessibleDescription(WRITING);
    }

    view.job = { ...view.job, step: "read", skipped: ["code_map"] };
    await poll();
    expect(steps()).toEqual([
      "Getting GraphifyDone",
      "Mapping the codeSkipped",
      "Reading the projectRunning",
    ]);
    expect(said()).toBe("Step 3 of 3: Reading the project");
  });

  it("reads the job every 2 seconds, and loads the text when it ends in another tab", async () => {
    running();
    show();
    await screen.findByText(WRITING, { selector: "p" });
    act(() => {
      tab.show(false);
    });
    const project = reads(P);
    drafted();
    await waitFor(
      async () => {
        expect(await source()).toHaveValue(TEXT);
      },
      { timeout: 3500 },
    );
    expect(reads(P)).toBeGreaterThan(project);
    expect(document.body).toHaveFocus(); // the other tab keeps the focus
    const after = reads(`${P}/context`);
    await new Promise((resolve) => setTimeout(resolve, 2300));
    expect(reads(`${P}/context`)).toBe(after); // nothing polls any more
  }, 10_000);

  it("reads again when the window gets the focus", async () => {
    show();
    await screen.findByText(OFFER);
    running();
    act(() => {
      focusManager.setFocused(false);
      focusManager.setFocused(true);
    });
    expect(await screen.findByText(WRITING, { selector: "p" })).toBeVisible();
    focusManager.setFocused(undefined);
  });

  it("keeps the steps while the daemon doesn't answer, and goes on after it", async () => {
    running();
    show();
    await screen.findByText(WRITING, { selector: "p" });
    down = true;
    await poll();
    expect(steps()).toHaveLength(3);
    expect(screen.queryByRole("alert")).toBeNull();
    down = false;
    view = { ...view, job: null }; // it was started again, and the job is gone
    await poll();
    expect(await screen.findByText(OFFER)).toBeVisible();
    expect(await source()).not.toHaveAttribute("readonly");
  });

  it("shows Cancelling… until the job has ended, then the offer again", async () => {
    const { user } = show();
    await user.click(await find("Describe it from the code"));
    await find("Cancel");
    expect(panel()).toHaveFocus();
    POST.mockImplementationOnce(() => ok(view.job)); // it still stops after 15 s
    await user.click(button("Cancel"));
    await waitFor(() => {
      expect(button("Cancelling…")).toBeDisabled();
    });
    expect(said()).toBe("Cancelling…");
    await poll();
    expect(button("Cancelling…")).toBeDisabled();
    running();
    view.job = { ...JOB, state: "cancelled" };
    await poll();
    expect(await screen.findByText(OFFER)).toBeVisible();
    expect(said()).toBe(CANCELLED);
    expect(screen.getAllByText(CANCELLED)).toHaveLength(2); // also to see
    expect(screen.queryByRole("alert")).toBeNull();
    expect(panel()).toHaveFocus();
  });

  it("says why it couldn't be cancelled", async () => {
    running();
    const { user } = show();
    POST.mockImplementation(() => Promise.reject(apiError(500, "boom")));
    await user.click(await find("Cancel"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't cancel: boom",
    );
    expect(button("Cancel")).toBeEnabled();
  });
});

describe("after a failure", () => {
  beforeEach(() => {
    view.job = { ...JOB, state: "failed", error: "usage limit reached" };
  });

  it("says why and tries again", async () => {
    const { user } = show();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't describe the project: usage limit reached",
    );
    expect(screen.queryByText(OFFER)).toBeNull();
    await user.click(button("Try again"));
    expect(posts("/draft")).toEqual([{ replace: false }]);
    expect(await screen.findByText(WRITING, { selector: "p" })).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("lets the user write", async () => {
    const { user } = show();
    await user.click(await find("Write it myself"));
    expect(await source()).toHaveFocus();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(OFFER)).toBeNull();
  });

  it("keeps the bar of the text that is there", async () => {
    content = TEXT;
    view = { ...view, state: "unconfirmed", described: true };
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("usage limit");
    expect(button("Confirm")).toBeEnabled();
    expect(button("Try again")).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Draft again" })).toBeNull();
  });
});

const features = (count: number, what = "In full.") =>
  Array.from({ length: count }, (_, n) => ({
    name: `Feature ${String(n)}`,
    what,
  }));

describe("the bar of an unconfirmed text", () => {
  beforeEach(() => {
    content = TEXT;
    view = { ...view, state: "unconfirmed", described: true };
  });

  it("says whose text it is", async () => {
    const { unmount } = show();
    expect(
      await screen.findByText(DRAFTED, { selector: "span" }),
    ).toBeVisible();
    for (const part of ["Shortened", "Left out", "Couldn't be confirmed"]) {
      expect(panel()).not.toHaveTextContent(part);
    }
    unmount();
    view = { ...view, described: false, edited: true };
    show();
    expect(await screen.findByText(OWN, { selector: "span" })).toBeVisible();
    expect(screen.queryByText(DRAFTED)).toBeNull();
  });

  it("can't be confirmed before it is saved", async () => {
    const { user } = show();
    await find("Confirm");
    await user.type(await source(), "!");
    for (const name of ["Confirm", "Draft again"]) {
      expect(button(name)).toBeDisabled();
      expect(button(name)).toHaveAccessibleDescription(UNSAVED);
    }
    await user.keyboard("{Control>}s{/Control}");
    await waitFor(() => {
      expect(button("Confirm")).toBeEnabled();
    });
    expect(await source()).toHaveFocus(); // typing isn't interrupted
  });

  it("drafts again, and asks first when the text was changed", async () => {
    const { user, unmount } = show();
    await user.click(await find("Draft again"));
    expect(posts("/draft")).toEqual([{ replace: false }]);
    unmount();

    view = { ...view, job: null, edited: true };
    show();
    await user.click(await find("Draft again"));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAccessibleName("Replace your text with a new draft?");
    expect(dialog).toHaveTextContent("Your changes are lost.");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(posts("/draft")).toHaveLength(1);
    expect(button("Draft again")).toHaveFocus();
    await user.click(button("Draft again"));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Draft again",
      }),
    );
    expect(posts("/draft").at(-1)).toEqual({ replace: true });
    await find("Cancel");
    expect(panel()).toHaveFocus();
  });

  it("lists what isn't in the text, closed when it is long", async () => {
    const claim = {
      claim: "Pays by card",
      source: "README.md",
      why: "No code",
    };
    view = {
      ...view,
      shortened: features(4),
      left_out: features(1, "Left."),
      unconfirmed: [claim, { ...claim, source: null }, claim],
    };
    const { user } = show();
    const short = await screen.findByText("Shortened to fit (4)");
    expect(screen.getByText("Feature 3")).not.toBeVisible();
    expect(screen.getByText("Left.")).toBeVisible();
    expect(screen.getByText("Left out (1)")).toBeVisible();
    const claims = screen.getByRole("list", {
      name: "Couldn't be confirmed in the code (3)",
    });
    expect(
      within(claims)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Pays by cardREADME.md: No code",
      "Pays by cardNo code",
      "Pays by cardREADME.md: No code",
    ]);
    await user.click(short);
    expect(screen.getByText("Feature 3")).toBeVisible();
  });

  it("copies exactly the full text, and shows markup as text", async () => {
    const claim = { claim: EVIL, source: EVIL, why: EVIL };
    view = {
      ...view,
      shortened: [{ name: EVIL, what: EVIL }],
      unconfirmed: [claim],
      commits_to: EVIL,
      job: { ...JOB, state: "succeeded", notes: [EVIL] },
    };
    const { user } = show();
    await user.click(await find(`Copy the text of ${EVIL}`));
    expect(await navigator.clipboard.readText()).toBe(EVIL);
    expect(await screen.findByText("Copied")).toBeVisible();
    expect(within(panel()).getAllByText(EVIL)).toHaveLength(5);
    await user.click(button("Confirm"));
    expect(screen.getByRole("dialog")).toHaveTextContent(
      `SpoolHQ commits CONTEXT.md to ${EVIL}.`,
    );
    for (const tag of ["img", "strong", "a"]) {
      expect(panel().querySelector(tag)).toBeNull();
    }
  });

  it("shows the job's notes, also that the user's text stayed", async () => {
    const note = "You changed CONTEXT.md meanwhile, so your text stays";
    running();
    show();
    await screen.findByText(WRITING, { selector: "p" });
    drafted({ described: false, edited: true }, { kept: true, notes: [note] });
    await poll();
    expect(await within(panel()).findByText(note)).toBeVisible();
    // With the plan on the machine that text counts as confirmed, and there is no bar.
    expect(screen.getAllByText(note)).toHaveLength(2);
  });
});

describe("Confirm", () => {
  beforeEach(() => {
    content = TEXT;
    view = { ...view, state: "unconfirmed", described: true };
  });

  it("confirms at once when nothing is committed", async () => {
    const { user } = show();
    await user.click(await find("Confirm"));
    expect(await screen.findByText("CONTEXT.md is confirmed")).toBeVisible();
    expect(posts("/confirm")).toEqual([{ etag: '"e1"' }]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(panel()).toHaveTextContent(/^$/);
    expect(panel()).toHaveFocus();
  });

  it("keeps an error in the bar, and can be tried again", async () => {
    POST.mockImplementationOnce(() => Promise.reject(apiError(409, "busy")));
    const { user } = show();
    await user.click(await find("Confirm"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't confirm: busy",
    );
    await user.click(button("Confirm"));
    expect(await screen.findByText("CONTEXT.md is confirmed")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("moves the focus to a conflict, also when the answer took a while", async () => {
    POST.mockImplementationOnce(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
      throw changedOnDisk();
    });
    const { user } = show();
    await user.click(await find("Confirm"));
    const conflict = await screen.findByRole("alert");
    expect(conflict).toHaveTextContent("CONTEXT.md changed on disk");
    await waitFor(() => {
      expect(conflict).toHaveFocus();
    });
  });

  it.each([
    [false, "SpoolHQ commits CONTEXT.md to trunk. ", "Commit"],
    [
      true,
      "SpoolHQ commits CONTEXT.md to trunk and pushes it. ",
      "Commit and push",
    ],
  ])("says first where it goes (pushes: %s)", async (pushes, where, action) => {
    view = { ...view, commits_to: "trunk", pushes };
    const { user } = show();
    await user.click(await find("Confirm"));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(
      `${where}In a public repository everyone can read it.`,
    );
    expect(posts("/confirm")).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(posts("/confirm")).toEqual([]);
    expect(button("Confirm")).toHaveFocus();
    await user.click(button("Confirm"));
    await user.click(button(action));
    expect(await screen.findByText("CONTEXT.md is confirmed")).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(panel()).toHaveFocus();
  });

  it("keeps an error in the dialog, and can be tried again", async () => {
    view = { ...view, commits_to: "main" };
    POST.mockImplementationOnce(() =>
      Promise.reject(apiError(409, "main is protected")),
    );
    const { user } = show();
    await user.click(await find("Confirm"));
    await user.click(button("Commit"));
    const alert = await within(screen.getByRole("dialog")).findByRole("alert");
    expect(alert).toHaveTextContent("main is protected");
    expect(alert).toHaveFocus();
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    await user.click(button("Commit"));
    expect(await screen.findByText("CONTEXT.md is confirmed")).toBeVisible();
  });
});

describe("the whole way, with the keyboard alone", () => {
  /** Tab until `name` has the focus. */
  async function tabTo(user: ReturnType<typeof userEvent.setup>, name: string) {
    for (let n = 0; n < 40; n++) {
      if (document.activeElement === screen.queryByRole("button", { name })) {
        return;
      }
      await user.tab();
    }
    throw new Error(`no way to ${name}`);
  }

  async function draftAndEdit() {
    const { user } = show();
    await find("Describe it from the code");
    await tabTo(user, "Describe it from the code");
    await user.keyboard("{Enter}");
    await find("Cancel");
    expect(panel()).toHaveFocus();
    expect(said()).toBe("Step 1 of 3: Getting Graphify");
    await user.tab();
    expect(button("Cancel")).toHaveFocus();
    drafted({ commits_to: "main", pushes: true });
    await poll();
    await waitFor(async () => {
      expect(await source()).toHaveValue(TEXT);
    });
    expect(said()).toBe(DRAFTED);
    expect(panel()).toHaveFocus();
    const editor = await source();
    while (document.activeElement !== editor) {
      await user.tab();
    }
    await user.keyboard("{Control>}{End}{/Control} Mine.");
    expect(button("Confirm")).toBeDisabled();
    return user;
  }
  const back = async (
    user: ReturnType<typeof userEvent.setup>,
    name: string,
  ) => {
    while (document.activeElement !== button(name)) {
      await user.tab({ shift: true });
    }
  };

  it("offers, drafts, saves the correction by itself, and confirms", async () => {
    const user = await draftAndEdit();
    await waitFor(
      () => {
        expect(button("Confirm")).toBeEnabled();
      },
      { timeout: 2500 },
    );
    await back(user, "Confirm");
    await user.keyboard("{Enter}");
    await tabTo(user, "Commit and push");
    await user.keyboard("{Enter}");
    expect(await screen.findByText("CONTEXT.md is confirmed")).toBeVisible();
    expect(content).toBe(`${TEXT} Mine.`);
    expect(posts("/confirm")).toEqual([{ etag: '"e3"' }]);
    expect(panel()).toHaveFocus();
    expect(said()).toBe("");
  }, 15_000);

  it("solves a conflict on the way", async () => {
    const user = await draftAndEdit();
    await waitFor(
      () => {
        expect(button("Confirm")).toBeEnabled();
      },
      { timeout: 2500 },
    );
    content = "# Another window's";
    version += 1;
    await back(user, "Confirm");
    await user.keyboard("{Enter}");
    await tabTo(user, "Commit and push");
    await user.keyboard("{Enter}");
    const conflict = await screen.findByRole("alert");
    expect(conflict).toHaveTextContent("CONTEXT.md changed on disk");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(conflict).toHaveFocus();
    expect(button("Confirm")).toBeDisabled();
    await tabTo(user, "Keep mine");
    await user.keyboard("{Enter}");
    await waitFor(() => {
      expect(button("Confirm")).toBeEnabled();
    });
    expect(screen.queryByRole("dialog")).toBeNull(); // it doesn't open by itself
    await user.click(button("Confirm"));
    await user.click(button("Commit and push"));
    expect(await screen.findByText("CONTEXT.md is confirmed")).toBeVisible();
    expect(content).toBe(`${TEXT} Mine.`);
  }, 15_000);
});

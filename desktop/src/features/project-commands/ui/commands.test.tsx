import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, type Schemas } from "@/shared/api";

import { commandsFrom } from "../model/commands-form";
import { CommandsSection } from "./CommandsSection";
import { FailingCommands } from "./FailingCommands";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn() } };
});

type Handler = (path: string, init?: unknown) => unknown;
const GET = vi.mocked(api.GET) as unknown as ReturnType<typeof vi.fn<Handler>>;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;
type Check = Schemas["CommandsCheckView"];

const URL = "/api/projects/{name}/commands/check";
const ok = (data: unknown) =>
  Promise.resolve({ data, response: new Response() });
const button = (name: string | RegExp) => screen.getByRole("button", { name });

let active: boolean;
let project: Record<string, unknown>;
let check: Check | null;

beforeEach(() => {
  vi.resetAllMocks();
  active = false;
  check = null;
  project = { name: "demo", plan: {}, confirmation: null, commands_check: [] };
  GET.mockImplementation((path) =>
    ok(
      path === URL
        ? check
        : path === "/api/projects/{name}"
          ? project
          : { active, run: null },
    ),
  );
  POST.mockImplementation((path) => {
    if (path === URL) {
      check = { state: "running", commands: {}, results: [], message: null };
    }
    return ok(check);
  });
});

const SETTINGS = {
  commands: {
    install: "just install",
    test: "just test",
    smoke: "just smoke",
    lock: "just lock",
  },
};

function Section({ error = null }: { error?: string | null }) {
  const [form, setForm] = useState(() => commandsFrom(SETTINGS));
  return (
    <CommandsSection
      project="demo"
      settings={SETTINGS}
      form={form}
      errorFor={(field) => (field === "commands.lint" ? error : null)}
      onChange={setForm}
    />
  );
}

const show = (ui: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>,
  );

describe("the Commands section", () => {
  it("shows each command, and the others to read", async () => {
    show(<Section error="shell syntax isn't supported" />);
    expect(screen.getByLabelText("Install")).toHaveValue("just install");
    expect(screen.getByLabelText("Lint")).toHaveAttribute(
      "placeholder",
      "Not set",
    );
    expect(screen.getByRole("alert")).toHaveTextContent("shell syntax");
    expect(button("Check lint")).toHaveAccessibleDescription(
      "Set the command first",
    );
    expect(screen.getByText("just smoke")).toBeVisible();
    expect(screen.getByText("Change it in project.yaml")).toBeVisible();
    await waitFor(() => {
      expect(GET).toHaveBeenCalledWith(URL, expect.anything());
    });
  });

  it("checks the typed command after install, and shows its output", async () => {
    show(<Section />);
    await userEvent.clear(screen.getByLabelText("Test"));
    await userEvent.type(screen.getByLabelText("Test"), "just check");
    const commands = { install: "just install", test: "just check" };
    POST.mockImplementation(() => {
      check = {
        state: "done",
        commands,
        results: [
          {
            gate: "install",
            command: "just install",
            status: "passed",
            output: "",
          },
          {
            gate: "test",
            command: "just check",
            status: "failed",
            output: "<b>1 failed</b>",
          },
        ],
        message: null,
      };
      return ok({ ...check, state: "running", results: [] });
    });
    await userEvent.click(button("Check test"));
    expect(POST).toHaveBeenCalledWith(URL, {
      params: { path: { name: "demo" } },
      body: { commands },
    });
    expect(button("Check install")).toHaveAccessibleDescription(
      "A check is running",
    );
    expect(await screen.findByText("Failed on the last commit")).toBeVisible();
    expect(screen.getByText("Passed on the last commit")).toBeVisible();
    await userEvent.click(screen.getByText("Output of test"));
    expect(screen.getByText("<b>1 failed</b>")).toBeVisible();
    // Another text wasn't checked.
    await userEvent.type(screen.getByLabelText("Test"), "s");
    expect(screen.queryByText("Failed on the last commit")).toBeNull();
  });

  it("says which ticket sets a command up, and lets it be changed", async () => {
    project.waiting_commands = { ticket: "T12", commands: ["test", "lock"] };
    show(<Section />);
    // Under the field, as the button's reason, and under `lock`, which is only read here.
    expect(await screen.findAllByText("T12 sets this up")).toHaveLength(3);
    expect(screen.getByText("just lock")).toHaveTextContent("T12 sets this up");
    expect(screen.getByText("just smoke")).not.toHaveTextContent("T12");
    expect(button("Check test")).toHaveAccessibleDescription(
      "T12 sets this up",
    );
    expect(button("Check install")).toBeEnabled();
    await userEvent.clear(screen.getByLabelText("Test"));
    await userEvent.type(screen.getByLabelText("Test"), "make test");
    expect(screen.getAllByText("T12 sets this up")).toHaveLength(1);
    expect(button("Check test")).toBeEnabled();
  });

  it("can only be read while a run is active, and says why", async () => {
    active = true;
    show(<Section />);
    expect(
      await screen.findByText(
        "A run is using them. Change them when it is finished.",
      ),
    ).toBeVisible();
    expect(screen.getByLabelText("Test")).toHaveAttribute("readonly");
    expect(button("Check test")).toBeDisabled();
  });
});

describe("the bar for commands that fail", () => {
  const entry = {
    gate: "test",
    command: "just test",
    status: "failed",
    commit: "c",
    time: "t",
    output: "<i>no</i>",
  };

  it("isn't there without a failure", async () => {
    show(<FailingCommands project="demo" onOpenSettings={vi.fn()} />);
    await waitFor(() => {
      expect(GET).toHaveBeenCalled();
    });
    expect(screen.queryByRole("region")).toBeNull();
  });

  it("says what failed, and checks the project's own commands again", async () => {
    project.commands_check = [entry];
    const onOpenSettings = vi.fn();
    show(<FailingCommands project="demo" onOpenSettings={onOpenSettings} />);
    const bar = await screen.findByRole("region", {
      name: "Commands that fail",
    });
    expect(bar).toHaveTextContent(
      "just test failed before any change. Tickets can't pass until it does.",
    );
    await userEvent.click(screen.getByText("Output of test"));
    expect(screen.getByText("<i>no</i>")).toBeVisible();
    // 12 lines and the padding; a longer output scrolls inside.
    expect(screen.getByText("<i>no</i>")).toHaveClass(
      "max-h-[calc(12lh+1rem)]",
      "overflow-auto",
    );
    await userEvent.click(button("Open Settings"));
    expect(onOpenSettings).toHaveBeenCalled();

    await userEvent.click(button("Check again"));
    expect(POST).toHaveBeenCalledWith(URL, {
      params: { path: { name: "demo" } },
      body: { commands: null },
    });
    project = { ...project, commands_check: [] };
    await userEvent.click(button("Checking… Stop"));
    expect(POST).toHaveBeenCalledWith(`${URL}/cancel`, expect.anything());
    check = { state: "done", commands: {}, results: [], message: null };
    await waitFor(() => {
      expect(screen.queryByRole("region")).toBeNull(); // the project was read again
    });
  });
});

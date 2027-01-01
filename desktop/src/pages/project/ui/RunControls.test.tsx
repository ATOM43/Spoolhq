import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CONFIRM_FIRST, type ProjectDetail } from "@/entities/project";
import type { CurrentRun } from "@/entities/run";
import { api, queryKeys } from "@/shared/api";

import { formatUsage, guidance, panelState } from "../model/state";
import { RunControls } from "./RunControls";

vi.mock("@/shared/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, api: { POST: vi.fn() } };
});

type Handler = (path: string, init?: unknown) => unknown;
const POST = vi.mocked(api.POST) as unknown as ReturnType<
  typeof vi.fn<Handler>
>;

function project(extra: Partial<ProjectDetail> = {}): ProjectDetail {
  return {
    name: "demo",
    done: 0,
    total: 3,
    run_state: "idle",
    needs_you: 0,
    latest_seq: 0,
    draft: 0,
    has_spec: true,
    unattended: false,
    repo: "/code/demo",
    default_branch: "main",
    remote: null,
    invalid_tickets: 0,
    plan: { place: "machine", open_move: null, gone: false },
    ready: 0,
    unblock_queued: 0,
    needs_model: false,
    first_plan: true,
    next_ticket: null,
    idle: null,
    remaining_h: 3,
    ...extra,
  };
}

type Run = NonNullable<CurrentRun["run"]>;

function current(run: Partial<Run> | null, active = true): CurrentRun {
  return {
    project: "demo",
    active,
    working: active,
    run:
      run === null
        ? null
        : {
            id: 1,
            kind: "ticket",
            ticket_id: "T15",
            status: "running",
            reason: null,
            started_at: "2026-11-01T12:00:00Z",
            ended_at: null,
            reset_at: null,
            progress_note: null,
            ...run,
          },
    attempts: 2,
    input_tokens: 80_000,
    output_tokens: 4_000,
    cost_micro_usd: null,
    phases: [{ id: 3, text: "Gates" }],
    last_merged: null,
    latest_seq: 3,
  };
}

function show(
  detail: ProjectDetail,
  run: CurrentRun | undefined,
  planning = false,
) {
  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: Infinity } },
  });
  client.setQueryData(queryKeys.project("demo"), detail);
  render(
    <QueryClientProvider client={client}>
      <RunControls
        project="demo"
        state={panelState(detail, run, planning)}
        usage={formatUsage(run)}
        offline={null}
      />
    </QueryClientProvider>,
  );
}

const button = (name: RegExp | string) => screen.getByRole("button", { name });

function expectDisabled(reason: string) {
  for (const name of [/^Run next/, "Run all"]) {
    expect(button(name)).toBeDisabled();
    expect(button(name)).toHaveAccessibleDescription(reason);
  }
}

describe("run controls", () => {
  it("starts nothing before the repository's commands are confirmed", () => {
    const confirmation = { hash: "h", first: true, changes: [] };
    const ready = { next_ticket: "T01", ready: 1, confirmation };
    show(project(ready), current(null, false));
    expectDisabled(CONFIRM_FIRST);
    cleanup();
    const paused = { status: "paused", reason: "Check them" } as const;
    show(project({ run_state: "paused", confirmation }), current(paused));
    expect(button("Resume")).toBeDisabled();
    expect(button("Resume")).toHaveAccessibleDescription(CONFIRM_FIRST);
    expect(button("Cancel")).toBeEnabled();
  });

  beforeEach(() => {
    POST.mockReset();
    POST.mockResolvedValue({ data: {}, response: new Response() });
  });

  it("no spec (blank or the starter, per has_spec): Write a spec first", () => {
    show(project({ total: 0, has_spec: false }), current(null, false));
    expectDisabled("Write a spec first");
  });

  it("no spec but a ready ticket: Run next works", () => {
    show(
      project({ total: 1, has_spec: false, next_ticket: "T01" }),
      current(null, false),
    );
    expect(button("Run next (T01)")).toBeEnabled();
    expect(button("Run next (T01)")).not.toHaveAccessibleDescription(
      "Write a spec first",
    );
  });

  it("spec but no plan: Generate a plan first", () => {
    show(project({ total: 0 }), current(null, false));
    expectDisabled("Generate a plan first");
  });

  it("planning: Planner is running", () => {
    show(project({ total: 0 }), current(null, false), true);
    expectDisabled("Planner is running");
  });

  it("planning beside a ready ticket: Run next and Run all work", () => {
    show(project({ next_ticket: "T01" }), current(null, false), true);
    expect(button("Run next (T01)")).toBeEnabled();
    expect(button("Run all")).toBeEnabled();
  });

  it("planning beside a running ticket: the header stays the ticket's", () => {
    show(project(), current({ status: "running" }), true);
    expect(button("Pause")).toBeEnabled();
    expect(button("Cancel")).toBeEnabled();
    expect(screen.queryByText("Planner is running")).toBeNull();
  });

  it("draft plan: Approve the plan first", () => {
    show(
      project({
        idle: { code: "plan_not_approved", ticket_ids: ["T01"], message: "" },
      }),
      current(null, false),
    );
    expectDisabled("Approve the plan first");
  });

  it("no test command: says to set the stack commands", () => {
    const message = "This project has no test command yet. Set it in Settings";
    show(
      project({ idle: { code: "no_commands", ticket_ids: [], message } }),
      current(null, false),
    );
    expectDisabled(message);
    expect(button("Open Settings")).toBeEnabled();
  });

  it("asks once per start while the tests fail on their own", async () => {
    const check = {
      gate: "test",
      command: "just test",
      status: "failed",
      commit: "c",
      time: "t",
      output: "",
    } as const;
    show(
      project({ next_ticket: "T11", commands_check: [check] }),
      current(null, false),
    );
    const question = "The tests failed at the last check. Start anyway?";
    for (const [name, path] of [
      [/^Run next/, "/api/projects/{name}/run/next"],
      ["Run all", "/api/projects/{name}/run/all"],
    ] as const) {
      POST.mockClear();
      await userEvent.click(button(name));
      expect(screen.getByRole("dialog", { name: question })).toBeVisible();
      await userEvent.click(button("Not now"));
      expect(POST).not.toHaveBeenCalled();
      await userEvent.click(button(name));
      await userEvent.click(button("Start anyway"));
      expect(POST).toHaveBeenCalledExactlyOnceWith(path, {
        params: { path: { name: "demo" } },
      });
    }
  });

  it("names the files of an unclean checkout, a line each", async () => {
    POST.mockRejectedValueOnce(
      new Error("repo /code/demo has uncommitted changes:\n  ?? a.txt"),
    );
    show(project({ next_ticket: "T11" }), current(null, false));
    await userEvent.click(button(/^Run next/));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("?? a.txt");
    expect(alert).toHaveClass("whitespace-pre-line");
  });

  it("approved and idle: Run next names the ticket and starts it", async () => {
    show(project({ next_ticket: "T11" }), current(null, false));
    expect(button("Run all")).toBeEnabled();
    await userEvent.click(button("Run next (T11)"));
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/run/next", {
      params: { path: { name: "demo" } },
    });
  });

  it.each([
    ["all", "Run all · T15 · attempt 2 · 1 of 3 merged"],
    ["queue", "Unblock queue · T15 · attempt 2"],
    ["next", "T15 only · attempt 2"],
    ["ticket", "T15 only · attempt 2"],
  ] as const)("running with mode %s says %s", (mode, text) => {
    show(project({ done: 1 }), { ...current({}), mode });
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it("after a single ticket: says that others are ready; not after Run all", () => {
    const done = current({ status: "done", ticket_id: "T20" }, false);
    const text = "T20 finished. 3 tickets are ready.";
    const ready = project({ ready: 3, next_ticket: "T21" });
    show(ready, { ...done, mode: "ticket" });
    expect(screen.getByText(text)).toBeInTheDocument();
    cleanup();
    show(ready, { ...done, mode: "all" });
    expect(screen.queryByText(text)).toBeNull();
    cleanup();
    show(project({ ready: 1, next_ticket: "T21" }), { ...done, mode: "next" });
    expect(
      screen.getByText("T20 finished. 1 ticket is ready."),
    ).toBeInTheDocument();
  });

  it("agents that can't start: both say why", () => {
    show(
      project({
        next_ticket: "T01",
        agents_problem: "no model is set for claude-code-cli",
      }),
      current(null, false),
    );
    expectDisabled("No model is set for claude-code-cli");
  });

  it("only queued tickets: Run all works, Run next doesn't", () => {
    show(project({ unblock_queued: 2 }), current(null, false));
    expect(button("Run all")).toBeEnabled();
    expect(button(/^Run next/)).toBeDisabled();
  });

  it("running: shows Pause, and Cancel through a confirm", async () => {
    show(project({ run_state: "running" }), current({}));
    expect(screen.getByText("Running T15 · attempt 2")).toBeInTheDocument();
    expect(button("Pause")).toBeEnabled();
    expect(screen.queryByRole("button", { name: /^Run next/ })).toBeNull();
    await userEvent.click(button("Cancel"));
    const dialog = screen.getByRole("dialog", { name: "Cancel T15?" });
    expect(dialog).toHaveTextContent(
      "The worktree is removed and the ticket returns to Ready. Finished attempts stay in git, and the ticket's history says how to get them back; work that isn't committed is lost. Used so far: 84k tokens.",
    );
    expect(POST).not.toHaveBeenCalled();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Cancel run" }),
    );
    expect(POST).toHaveBeenCalledWith("/api/projects/{name}/run/cancel", {
      params: { path: { name: "demo" } },
    });
  });

  it("paused by the user: Resume and Cancel", () => {
    show(project({ run_state: "paused" }), current({ status: "paused" }));
    expect(button("Resume")).toBeEnabled();
    expect(button("Cancel")).toBeEnabled();
  });

  it("paused until a time: names the reason and when it resumes, offers Resume now and Cancel", () => {
    const reset = "2026-11-01T14:30:00";
    const at = new Date(reset).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    });
    show(
      project({ run_state: "paused" }),
      current({
        status: "paused",
        reset_at: reset,
        reason:
          "the implementer's provider is overloaded; automatic resume 1 of 3",
      }),
    );
    expect(
      screen.getByText(
        `Paused T15 · the implementer's provider is overloaded; automatic resume 1 of 3 · resumes ${at}`,
      ),
    ).toBeInTheDocument();
    expect(button("Resume now")).toBeEnabled();
    expect(button("Cancel")).toBeEnabled();
  });

  it("paused for a person after the overload resumes: names why, offers Resume", () => {
    const reason =
      "the implementer's provider is overloaded after 3 automatic resumes " +
      "(limits.max_overload_resumes); resume the run to try again, or cancel it";
    show(
      project({ run_state: "paused" }),
      current({ status: "paused", reason }),
    );
    expect(screen.getByText(`Paused T15 · ${reason}`)).toBeInTheDocument();
    expect(button("Resume")).toBeEnabled();
  });

  describe("interrupted", () => {
    const interrupted = current(
      { id: 41, status: "interrupted", reason: "the daemon stopped" },
      false,
    );

    it("says so with its reason, and offers Resume and Discard, never Run next", async () => {
      show(project({ next_ticket: "T16" }), interrupted);
      expect(
        screen.getByText("Interrupted T15 · the daemon stopped"),
      ).toBeInTheDocument();
      expect(screen.queryByText("Idle")).toBeNull();
      expect(screen.queryByRole("button", { name: /^Run/ })).toBeNull();
      await userEvent.click(button("Resume"));
      expect(POST).toHaveBeenCalledWith("/api/projects/{name}/run/resume", {
        params: { path: { name: "demo" }, query: { run_id: 41 } },
      });
    });

    it("Discard asks first", async () => {
      show(project(), interrupted);
      await userEvent.click(button("Discard"));
      const dialog = screen.getByRole("dialog", {
        name: "Discard T15's interrupted run?",
      });
      expect(POST).not.toHaveBeenCalled();
      await userEvent.click(
        within(dialog).getByRole("button", { name: "Discard run" }),
      );
      expect(POST).toHaveBeenCalledWith(
        "/api/projects/{name}/tickets/{ticket_id}/discard",
        { params: { path: { name: "demo", ticket_id: "T15" } } },
      );
    });

    it("shows a refusal next to the buttons", async () => {
      POST.mockRejectedValue(new Error("the reviewer can't run"));
      show(project(), interrupted);
      await userEvent.click(button("Resume"));
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "the reviewer can't run",
      );
    });

    it("is over once discarded", () => {
      show(project({ next_ticket: "T15", run_step: "discarded" }), interrupted);
      expect(button("Run next (T15)")).toBeEnabled();
      expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    });

    it("opens the project on the Run tab", () => {
      expect(panelState(project(), interrupted).tab).toBe("run");
    });
  });

  it("nothing ready: names the blocked ticket", () => {
    show(
      project({
        idle: {
          code: "blocked",
          ticket_ids: ["T09"],
          message: "T09 is blocked",
        },
      }),
      current(null, false),
    );
    expectDisabled("T09 is blocked — open it to unblock");
  });

  it("a run already going elsewhere: says so", () => {
    show(
      project({ idle: { code: "running", ticket_ids: ["T04"], message: "" } }),
      current(null, false),
    );
    expectDisabled("A run is already going");
  });

  it("all done: All tickets done", () => {
    show(
      project({
        done: 3,
        idle: { code: "all_done", ticket_ids: [], message: "" },
      }),
      current(null, false),
    );
    expectDisabled("All tickets done");
  });

  it("shows cost in USD for an API backend", () => {
    const run = current({});
    run.cost_micro_usd = 840_000;
    expect(formatUsage(run)).toBe("$0.84");
  });
});

describe("the tab a project opens on", () => {
  it("follows the state table", () => {
    const idle = current(null, false);
    expect(panelState(project({ total: 0 }), idle).tab).toBe("spec");
    expect(panelState(project({ next_ticket: "T01" }), idle).tab).toBe(
      "tickets",
    );
    expect(panelState(project(), current({})).tab).toBe("run");
  });
});

describe("the guidance line", () => {
  const line = (
    detail: ProjectDetail,
    run = current(null, false),
    planning = false,
  ) => guidance(detail, panelState(detail, run, planning));

  it("follows each state of the state table (screens spec, section 8)", () => {
    expect(line(project({ total: 0, has_spec: false }))).toBe(
      "No spec yet · write the spec first",
    );
    expect(line(project({ total: 0 }))).toBe(
      "No plan yet · write the spec, then generate a plan",
    );
    expect(line(project({ total: 0 }), current(null, false), true)).toBe(
      "Planning · the planner is drafting tickets",
    );
    expect(line(project({ total: 18, draft: 18, remaining_h: 38.5 }))).toBe(
      "Draft · 18 tickets · 38.5 h",
    );
  });

  it("asks to confirm a text that waits, instead of No spec yet", () => {
    const waits = project({
      total: 0,
      has_spec: false,
      context: { state: "unconfirmed", offered: true, described: true },
    });
    const confirm = "Confirm the text in the Spec tab";
    expect(line(waits)).toBe(confirm);
    expect(panelState(waits, current(null, false))).toMatchObject({
      reason: confirm,
    });
  });

  it("doesn't say No spec yet once a ticket exists", () => {
    const added = project({
      done: 0,
      total: 1,
      remaining_h: 1,
      has_spec: false,
      unattended: false,
      next_ticket: "T01",
    });
    expect(line(added)).not.toContain("No spec yet");
    expect(line(added)).toMatch(/^0 of 1 done · 1 h left/);
  });

  it("shows progress and usage once the plan is approved", () => {
    const approved = project({
      done: 14,
      total: 26,
      remaining_h: 31,
      next_ticket: "T15",
      usage: { tokens: 1_200_000, cost_usd: null },
    });
    expect(line(approved)).toBe("14 of 26 done · 31 h left · 1.2M tokens");
    expect(line(approved, current({}))).toBe(
      "14 of 26 done · 31 h left · 1.2M tokens",
    );
    expect(line(project({ done: 26, total: 26, remaining_h: 0 }))).toBe(
      "26 of 26 done",
    );
  });

  it("asks to fix project.yaml while it is invalid", () => {
    const broken = project({
      repo: null,
      settings_error: { file: "/w/project.yaml", field: "a", message: "b" },
    });
    expect(line(broken)).toBe(
      "Settings invalid · fix project.yaml, then Reload",
    );
    expect(panelState(broken, undefined)).toMatchObject({
      kind: "idle",
      reason: "Fix project.yaml first",
    });
  });
});

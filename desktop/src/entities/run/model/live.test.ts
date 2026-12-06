import { describe, expect, it } from "vitest";

import { isPlannerRunning, isRunLive } from "./live";
import type { CurrentRun } from "./queries";

function current(
  active: boolean,
  run: { kind?: string; status: string } | null,
): CurrentRun {
  return {
    project: "demo",
    active,
    working: active,
    run: run && {
      id: 1,
      kind: run.kind ?? "ticket",
      ticket_id: run.kind === "plan" ? "plan" : "T01",
      status: run.status,
      reason: null,
      started_at: "2026-12-06T10:00:00Z",
      ended_at: null,
      reset_at: null,
      progress_note: null,
    },
    attempts: 0,
    input_tokens: 0,
    output_tokens: 0,
    phases: [],
    latest_seq: 0,
  };
}

describe("isRunLive", () => {
  it("is live while running or paused", () => {
    expect(isRunLive(current(true, { status: "running" }))).toBe(true);
    expect(isRunLive(current(true, { status: "paused" }))).toBe(true);
  });

  it.each(["done", "blocked", "cancelled", "interrupted", "awaiting_approval"])(
    "a %s run is over even while active is still set",
    (status) => {
      expect(isRunLive(current(true, { status }))).toBe(false);
    },
  );

  it("is not live when the daemon says inactive, or before it answers", () => {
    expect(isRunLive(current(false, { status: "running" }))).toBe(false);
    expect(isRunLive(current(true, null))).toBe(false);
    expect(isRunLive(undefined)).toBe(false);
  });
});

describe("isPlannerRunning", () => {
  const planRun = (status: string) => current(false, { kind: "plan", status });

  it("is the planner while its run runs and the plan says planning", () => {
    expect(isPlannerRunning(planRun("running"), "planning")).toBe(true);
  });

  it("is not the acceptance-case writer that approving starts", () => {
    expect(isPlannerRunning(planRun("running"), "approved")).toBe(false);
  });

  it.each(["done", "blocked", "cancelled", "interrupted"])(
    "ends with a %s run even while the plan still says planning",
    (status) => {
      expect(isPlannerRunning(planRun(status), "planning")).toBe(false);
    },
  );

  it("lets one answer decide while the other loads", () => {
    expect(isPlannerRunning(planRun("running"), undefined)).toBe(true);
    expect(isPlannerRunning(undefined, "planning")).toBe(true);
    expect(isPlannerRunning(undefined, undefined)).toBe(false);
  });

  it("is not planning when the latest run is a ticket run", () => {
    expect(
      isPlannerRunning(current(true, { status: "running" }), "draft"),
    ).toBe(false);
  });
});

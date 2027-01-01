import { describe, expect, it } from "vitest";

import type { GatesReport, ReviewReport } from "@/entities/run";

import { gatesLine, reviewLine } from "./summary";

const FAILED = {
  stopped: false,
  results: [
    { name: "test", state: "failed" },
    { name: "lint", state: "passed" },
  ],
} as unknown as GatesReport;

describe("gatesLine", () => {
  it("tells waiting, not run and a result apart", () => {
    const waiting = gatesLine(null, true);
    const notRun = gatesLine(null, false);
    const result = gatesLine(FAILED, true);
    expect(waiting).toEqual({
      tone: "pending",
      text: "Gates: waiting for the result",
    });
    expect(notRun).toEqual({ tone: "none", text: "Gates: not run" });
    expect(result).toEqual({
      tone: "failed",
      text: "Gates: 1 of 2 passed · test failed",
    });
  });

  it("names a bug proof in words", () => {
    const report = (state: string) =>
      ({
        stopped: null,
        results: [
          { name: "test", state: "passed" },
          { name: "bug_proof", state },
        ],
      }) as unknown as GatesReport;
    expect(gatesLine(report("failed"), false).text).toBe(
      "Gates: 1 of 2 passed · Bug proof failed",
    );
    expect(gatesLine(report("not_checked"), false)).toEqual({
      tone: "passed",
      text: "Gates: 1 of 1 passed · Bug proof not checked",
    });
  });

  it("says that the agent never started, unless gates ran", () => {
    const text = "Gates: not run (the agent never started)";
    const stopped = {
      stopped: "refused",
      results: [],
    } as unknown as GatesReport;
    expect(gatesLine(null, false, true)).toEqual({ tone: "none", text });
    expect(gatesLine(stopped, false, true)).toEqual({ tone: "none", text });
    expect(gatesLine(FAILED, false, true).text).toContain("1 of 2 passed");
  });

  it.each([
    [["passed", "passed"], "passed", "2 of 2 passed"],
    [["passed", "failed"], "failed", "1 of 2 passed · acceptance failed"],
    [["passed", "timed_out"], "failed", "1 of 2 passed · acceptance timed out"],
    [["passed", "skipped"], "passed", "1 of 1 passed"],
    [
      ["passed", "not_checked"],
      "passed",
      "1 of 1 passed · acceptance not checked",
    ],
    [
      ["failed", "not_checked"],
      "failed",
      "0 of 1 passed · test failed · acceptance not checked",
    ],
    [
      ["skipped", "not_checked"],
      "none",
      "0 of 0 passed · acceptance not checked",
    ],
  ])("a test and an acceptance gate that are %j", (states, tone, text) => {
    const results = ["test", "acceptance"].map((name, i) => ({
      name,
      state: states[i],
    }));
    const report = { results } as unknown as GatesReport;
    expect(gatesLine(report, false)).toEqual({ tone, text: `Gates: ${text}` });
  });
});

describe("reviewLine", () => {
  it.each([
    [
      ["met", "not_checked"],
      [],
      "waiting",
      "some items not verified · 1 of 2 met",
    ],
    [
      ["not_met", "not_checked"],
      [],
      "failed",
      "changes requested · 0 of 2 met",
    ],
    [["met", "not_checked"], [{}], "failed", "changes requested · 1 of 2 met"],
  ])("items %j with scope findings %j", (results, findings, tone, text) => {
    const report = {
      verdict: "changes_requested",
      items: results.map((result) => ({ result })),
      scope_findings: findings,
    } as unknown as ReviewReport;
    expect(reviewLine(report, false)).toEqual({
      tone,
      text: `Review: ${text}`,
    });
  });

  it.each([
    [["T12"], "waiting", "some items not verified", "1 product problem"],
    [["T12", null], "failed", "changes requested", "2 product problems"],
  ])("counts product problems left for %j", (tickets, tone, label, count) => {
    const report = {
      verdict: "changes_requested",
      items: [{ result: "met" }, { result: "not_checked" }],
      scope_findings: [],
      product_problems: tickets.map((covered_by) => ({ covered_by })),
    } as unknown as ReviewReport;
    expect(reviewLine(report, false)).toEqual({
      tone,
      text: `Review: ${label} · 1 of 2 met · ${count}`,
    });
  });

  it("counts follow-ups apart from product problems", () => {
    const edge = { weight: "edge", covered_by: null };
    const report = {
      verdict: "approved",
      items: [{ result: "met" }],
      scope_findings: [],
      product_problems: [edge],
    } as unknown as ReviewReport;
    const line = "Review: approved · 1 of 1 met";
    expect(reviewLine(report, false).text).toBe(`${line} · 1 follow-up`);
    const both = {
      ...report,
      product_problems: [edge, edge, { ...edge, covered_by: "T12" }],
    } as unknown as ReviewReport;
    expect(reviewLine(both, false).text).toBe(
      `${line} · 1 product problem · 2 follow-ups`,
    );
  });

  it("counts a replaced decision as nothing to fix", () => {
    const report = {
      verdict: "changes_requested",
      items: [{ result: "met" }, { result: "not_checked" }],
      scope_findings: [],
      product_problems: [{ weight: "main", replaces_decision: 1 }],
    } as unknown as ReviewReport;
    expect(reviewLine(report, false)).toEqual({
      tone: "waiting",
      text: "Review: some items not verified · 1 of 2 met · replaces decision 001",
    });
  });

  it("calls unverified items beside a follow-up not verified, not failed", () => {
    const report = {
      verdict: "changes_requested",
      items: [{ result: "met" }, { result: "not_checked" }],
      scope_findings: [],
      product_problems: [{ weight: "edge", covered_by: null }],
    } as unknown as ReviewReport;
    expect(reviewLine(report, false).tone).toBe("waiting");
  });
});

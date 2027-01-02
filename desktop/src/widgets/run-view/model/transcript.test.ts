import { describe, expect, it } from "vitest";

import type { RunEvent } from "@/entities/run";

import { mergedCommit, stepStates, toRows } from "./transcript";

let seq = 0;
const ev = (type: string, data: Record<string, unknown> = {}): RunEvent => {
  seq += 1;
  return {
    seq,
    run_id: 1,
    attempt: 1,
    ticket: "T01",
    type,
    ts: new Date(Date.UTC(2026, 10, 7, 14, 0, 0, seq * 100)).toISOString(),
    data,
  };
};

describe("toRows", () => {
  it("shows SpoolHQ's formatting repair as its own row", () => {
    const [row] = toRows([
      ev("attempt.repair", {
        command: "just fmt",
        status: "passed",
        files: ["a.tsx", "b.tsx"],
        gates_passed: true,
      }),
    ]);
    expect(row).toEqual({
      kind: "repair",
      seq: row?.seq,
      command: "just fmt",
      files: ["a.tsx", "b.tsx"],
      refused: null,
      gatesPassed: true,
    });
  });

  it("shows each agent's model with its effort, also from an event without one", () => {
    const model = "claude-opus-5-6";
    const rows = toRows([
      ev("agent.started", { role: "implementer", model, effort: "high" }),
      ev("agent.started", { role: "reviewer", model, effort: null }),
      ev("agent.started", { model }),
    ]);
    expect(rows.map((row) => row.kind === "note" && row.text)).toEqual([
      "Implementer started: claude-opus-5-6 · high",
      "Reviewer started: claude-opus-5-6",
      "Agent started: claude-opus-5-6",
    ]);
  });

  it("joins a result to its call with the duration, and keeps the order", () => {
    const rows = toRows([
      ev("agent.tool_call", {
        id: "a",
        name: "Bash",
        input_summary: '{"command": "ls"}',
      }),
      ev("agent.message", { text: "hi" }),
      ev("agent.tool_result", { id: "a", text: "x", lines: 1, is_error: true }),
      ev("agent.tool_result", { id: "unknown", text: "y", lines: 1 }),
      ev("agent.warning", { text: "bad line", line: "{" }),
      ev("agent.rate_limit", { status: "allowed_warning", reset_at: null }),
      ev("agent.rate_limit", { status: "allowed", reset_at: null }),
      ev("step", { step: "gates", state: "running" }),
    ]);
    expect(rows.map((row) => row.kind)).toEqual([
      "tool",
      "message",
      "note",
      "note",
    ]);
    const tool = rows[0];
    expect(tool?.kind === "tool" && tool.seconds).toBeCloseTo(0.2);
    expect(tool?.kind === "tool" && tool.result?.isError).toBe(true);
  });

  it("shows a Codex exec that ran no command as its own tool row", () => {
    const text = "Codex's exec call ended without running any command";
    const [row] = toRows([
      ev("agent.tool_call", {
        id: "item_1",
        name: "exec",
        input_summary: '"(no command)"',
      }),
      ev("agent.tool_result", {
        id: "item_1",
        text,
        lines: 1,
        is_error: false,
      }),
    ]);
    expect(row).toMatchObject({
      kind: "tool",
      name: "exec",
      target: "(no command)",
      result: { text, isError: false },
    });
  });

  it("notes each move of the coverage high-water mark, and only that", () => {
    const rows = toRows([
      ev("integrate", { commit: "a", coverage_mark: 99.4 }),
      ev("integrate", {
        commit: "b",
        coverage_mark: 99.6,
        coverage_mark_before: 99.4,
      }),
      ev("integrate", { commit: "c" }),
      ev("integrate", {
        commit: "d",
        coverage_mark: 98.8,
        coverage_mark_before: 99.6,
      }),
      ev("coverage.reset", {
        coverage_mark: 97,
        coverage_mark_before: 98.8,
        reason: "dropped the importer",
      }),
      ev("coverage.reset", {
        coverage_mark: null,
        coverage_mark_before: 97,
        reason: null,
      }),
    ]);
    expect(rows.map((row) => row.kind === "note" && row.text)).toEqual([
      "Coverage high-water mark set at 99.4%",
      "Coverage high-water mark rose from 99.4% to 99.6%",
      "Coverage high-water mark moved from 99.6% to 98.8%: an older merge left the window",
      "You reset the coverage high-water mark from 98.8% to 97%: dropped the importer",
      "You reset the coverage high-water mark from 97% to none",
    ]);
  });

  it("notes what the code map does and why there is none, not other phases", () => {
    const rows = toRows([
      ev("run.phase", {
        phase: "implement",
        text: "T01 attempt 1 · implement",
      }),
      ev("run.phase", { phase: "code_map", text: "T01 · mapping the code" }),
      ev("run.phase", {
        phase: "code_map",
        text: "T01 · no code map: Graphify couldn't be downloaded (a · b)",
      }),
    ]);
    expect(rows.map((row) => (row.kind === "note" ? row.text : row))).toEqual([
      "mapping the code",
      "no code map: Graphify couldn't be downloaded (a · b)",
    ]);
  });

  it("notes a usage-limit pause and a new attempt", () => {
    const rows = toRows([
      ev("attempt.started", { number: 2, kind: "gate_retry" }),
      ev("run.status", {
        to: "paused",
        reason: "the implementer hit a usage limit",
        reset_at: "2026-11-07T14:30:00Z",
      }),
      ev("run.status", { to: "paused", reset_at: null }),
    ]);
    expect(rows.map((row) => row.kind === "note" && row.text)).toEqual([
      "Attempt 2 started (gate retry)",
      expect.stringMatching(
        /^Paused · the implementer hit a usage limit · resumes /,
      ),
    ]);
  });
});

describe("stepStates", () => {
  it("has a description's own steps for a describe run", () => {
    const step = (name: string, state: string) =>
      ev("step", { step: name, state });
    expect(
      stepStates(
        [
          step("graphify", "skipped"),
          step("code_map", "skipped"),
          step("read", "running"),
          step("read", "passed"),
        ],
        "describe",
      ),
    ).toEqual({ graphify: "skipped", code_map: "skipped", read: "passed" });
  });

  it("takes each step's latest state, and earlier steps count as passed", () => {
    const states = stepStates([
      ev("step", { step: "implement", state: "running" }),
      ev("step", { step: "implement", state: "passed" }),
      ev("step", { step: "gates", state: "failed" }),
      ev("step", { step: "bogus", state: "passed" }),
    ]);
    expect(states).toEqual({
      worktree: "passed",
      implement: "passed",
      gates: "failed",
      review: "pending",
      policy: "pending",
      integrate: "pending",
    });
  });

  it("is all pending before any step", () => {
    expect(Object.values(stepStates([]))).toEqual(Array(6).fill("pending"));
  });
});

it("mergedCommit takes the integrate event's short sha", () => {
  expect(mergedCommit([ev("integrate", { commit: "abcdef123456" })])).toBe(
    "abcdef1",
  );
  expect(mergedCommit([])).toBeNull();
});

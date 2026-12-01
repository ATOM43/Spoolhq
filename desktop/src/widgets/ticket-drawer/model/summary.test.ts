import { describe, expect, it } from "vitest";

import type { GatesReport } from "@/entities/run";

import { gatesLine } from "./summary";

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
});

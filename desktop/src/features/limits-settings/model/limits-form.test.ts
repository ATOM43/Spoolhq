import { describe, expect, it } from "vitest";

import {
  budgetError,
  DEFAULT_LIMITS,
  limitsFrom,
  limitsSummary,
  rangeError,
  withLimits,
} from "./limits-form";

describe("limits form", () => {
  it("shows the defaults for a file without limits and leaves it alone", () => {
    const base = { name: "demo" };
    expect(limitsFrom(base)).toEqual(DEFAULT_LIMITS);
    expect(withLimits(base, limitsFrom(base))).toBe(base);
  });

  it("writes only what changed and keeps the other limits", () => {
    const base = { limits: { gate_retries: 5, max_attempt_s: 900 } };
    const form = { ...limitsFrom(base), max_reviews: " 8 " };
    expect(withLimits(base, form)).toEqual({
      limits: { gate_retries: 5, max_attempt_s: 900, max_reviews: 8 },
    });
  });

  it("sends what isn't a number as typed, for the daemon to refuse", () => {
    const form = { ...DEFAULT_LIMITS, max_reviews: "many" };
    expect(withLimits({}, form)).toEqual({ limits: { max_reviews: "many" } });
  });

  it.each([
    ["0", "Must be a whole number from 1 to 10"],
    ["11", "Must be a whole number from 1 to 10"],
    ["", "Must be a whole number from 1 to 10"],
    ["1", null],
    ["10", null],
  ])("checks the range of %o", (max_reviews, error) => {
    expect(rangeError({ ...DEFAULT_LIMITS, max_reviews }, "max_reviews")).toBe(
      error,
    );
  });

  it("writes the token budget beside a budget in dollars, and takes it away", () => {
    const base = {
      agents: { default: "codex-cli", budget_per_ticket: { usd: 5 } },
    };
    const form = { ...limitsFrom(base), budget_tokens: "2000000" };
    const saved = withLimits(base, form);
    expect(saved).toEqual({
      agents: {
        default: "codex-cli",
        budget_per_ticket: { usd: 5, tokens: 2_000_000 },
      },
    });
    expect(limitsFrom(saved).budget_tokens).toBe("2000000");
    expect(limitsSummary(form)).toContain("2000000 tokens");
    expect(withLimits(saved, limitsFrom(base))).toEqual(base);
    const only = { agents: { budget_per_ticket: { tokens: 9 } } };
    expect(withLimits(only, limitsFrom({}))).toEqual({ agents: {} });
  });

  it.each([
    ["", null],
    ["1", null],
    ["0", "Must be a whole number above 0, or empty for no budget"],
    ["1.5", "Must be a whole number above 0, or empty for no budget"],
  ])("checks the budget %o", (budget_tokens, error) => {
    expect(budgetError({ ...DEFAULT_LIMITS, budget_tokens })).toBe(error);
  });

  it("sums them up in one line", () => {
    expect(limitsSummary(DEFAULT_LIMITS)).toBe(
      "3 retries after failed checks · 2 after a review · 4 reviews · 2 resolver actions",
    );
    expect(
      limitsSummary({
        gate_retries: "1",
        review_retries: "1",
        max_reviews: "1",
        max_resolutions: "1",
        budget_tokens: "",
      }),
    ).toBe(
      "1 retry after failed checks · 1 after a review · 1 review · 1 resolver action",
    );
  });
});

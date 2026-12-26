import { describe, expect, it } from "vitest";

import {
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
    ["0", "Must be a whole number from 1 to 20"],
    ["21", "Must be a whole number from 1 to 20"],
    ["", "Must be a whole number from 1 to 20"],
    ["1", null],
    ["20", null],
  ])("checks the range of %o", (max_reviews, error) => {
    expect(rangeError({ ...DEFAULT_LIMITS, max_reviews }, "max_reviews")).toBe(
      error,
    );
  });

  it("sums them up in one line", () => {
    expect(limitsSummary(DEFAULT_LIMITS)).toBe(
      "3 retries after failed checks · 2 after a review · 6 reviews · 3 resolver actions",
    );
    expect(
      limitsSummary({
        gate_retries: "1",
        review_retries: "1",
        max_reviews: "1",
        max_resolutions: "1",
      }),
    ).toBe(
      "1 retry after failed checks · 1 after a review · 1 review · 1 resolver action",
    );
  });
});

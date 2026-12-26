import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { LIMIT_KEYS, LIMITS, runLimits } from "./limits";

const MODEL = resolve(
  __dirname,
  "../../../../../daemon/src/spoolhq/services/projects/model.py",
);

describe("limits", () => {
  it("has the daemon's defaults and ranges", () => {
    const source = readFileSync(MODEL, "utf-8");
    for (const key of LIMIT_KEYS) {
      const field = new RegExp(`${key}: int = Field\\(([^)]*)\\)`).exec(source);
      const args = field?.[1] ?? "";
      const named = (name: string) =>
        Number(new RegExp(`${name}=(\\d+)`).exec(args)?.[1]);
      expect({
        fallback: named("default"),
        min: named("ge"),
        max: named("le"),
      }).toEqual(LIMITS[key]);
    }
  });

  it.each([
    [{}, 9], // 6 reviews + 3 retries after gates
    [{ gate_retries: 0, review_retries: 2, max_reviews: 1 }, 3],
    [{ review_retries: 0 }, 4], // the first rejection ends it
    [{ gate_retries: 10, review_retries: 10, max_reviews: 20 }, 30],
  ])("counts the free rounds in the most attempts: %o", (limits, most) => {
    expect(runLimits({ limits }).maxAttempts).toBe(most);
  });
});

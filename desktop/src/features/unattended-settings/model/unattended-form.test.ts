import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  RULES,
  unattendedFrom,
  waiverSummary,
  withUnattended,
} from "./unattended-form";

const RUN_SETTINGS = resolve(
  __dirname,
  "../../../../../daemon/src/spoolhq/services/projects/run_settings.py",
);

describe("unattended form", () => {
  it("offers exactly the rules the daemon's run.unattended_allow accepts", () => {
    const source = readFileSync(RUN_SETTINGS, "utf-8");
    const literal = /UnattendedRule = Literal\[([^\]]*)\]/.exec(source)?.[1];
    const accepted = [...(literal ?? "").matchAll(/"([a-z_]+)"/g)].map(
      (match) => match[1],
    );
    expect(accepted.length).toBeGreaterThan(0);
    expect(RULES.map((rule) => rule.name)).toEqual(accepted);
  });

  it("leaves settings without a run section untouched", () => {
    const base = { name: "demo" };
    expect(withUnattended(base, unattendedFrom(base))).toBe(base);
  });

  it("writes only what changed, in rule order, and drops an emptied budget", () => {
    const base = {
      run: {
        integration: "hold",
        unattended: true,
        unattended_allow: ["needs_human", "protected_paths"],
        budget_tokens: 5000,
      },
    };
    const form = unattendedFrom(base);
    expect(withUnattended(base, form)).toBe(base); // reordered file isn't an edit
    expect(
      withUnattended(base, {
        ...form,
        allow: [...form.allow, "new_dependencies"],
        budget_tokens: "",
        budget_minutes: " 45 ",
      }),
    ).toEqual({
      run: {
        integration: "hold",
        unattended: true,
        unattended_allow: [
          "protected_paths",
          "new_dependencies",
          "needs_human",
        ],
        budget_minutes: 45,
      },
    });
  });

  it("sends a budget that isn't a whole number as typed, for the daemon to refuse", () => {
    const form = {
      ...unattendedFrom({}),
      unattended: true,
      budget_tokens: "1e6",
    };
    expect(withUnattended({}, form)).toEqual({
      run: { unattended: true, budget_tokens: "1e6" },
    });
  });

  it("summarises the waivers, or says nothing when none is set", () => {
    expect(waiverSummary([])).toBeNull();
    expect(waiverSummary(["needs_human", "protected_paths"])).toBe(
      "2 waived: Merge changes to protected paths; Merge when the reviewer can't judge",
    );
  });
});

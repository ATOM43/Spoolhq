/** The shared `shared/glob-cases.json`: the form's `globProblem` gives every case its
 * expected outcome. The daemon's `glob_problem` reads the same file
 * (`daemon/tests/services/tickets/test_glob_cases.py`), so a rule changed on one side
 * alone fails one of the two. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { globProblem } from "./form";

interface Case {
  glob: string;
  valid: boolean;
  problem: string | null;
}

const FILE = resolve(__dirname, "../../../../../shared/glob-cases.json");
const CODES: [string, string][] = [
  ["Type a glob", "empty"],
  ["has no directory", "no_directory"],
  ["must be a relative path", "not_relative"],
  ["must start with a directory name", "wildcard_first"],
];

const code = (problem: string | null) =>
  problem === null
    ? null
    : (CODES.find(([phrase]) => problem.includes(phrase))?.[1] ?? problem);

describe("shared glob cases", () => {
  it("gives every case its expected outcome", () => {
    const { cases } = JSON.parse(readFileSync(FILE, "utf-8")) as {
      cases: Case[];
    };
    expect(cases.length).toBeGreaterThan(0);
    for (const c of cases) {
      const problem = globProblem(c.glob);
      expect({ glob: c.glob, valid: problem === null }).toEqual({
        glob: c.glob,
        valid: c.valid,
      });
      expect({ glob: c.glob, problem: code(problem) }).toEqual({
        glob: c.glob,
        problem: c.problem,
      });
    }
  });
});

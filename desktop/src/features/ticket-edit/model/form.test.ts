import { describe, expect, it } from "vitest";

import { globProblem, inputProblem } from "./form";

describe("globProblem", () => {
  it.each([
    ["backend/tests/test_items*.py", null],
    ["backend/tests/**", null],
    ["", "Type a glob like backend/tests/test_items*.py, or remove this entry"],
    [
      "*.py",
      "'*.py' has no directory: name the folder, like backend/tests/*.py",
    ],
    [
      "/abs/x.py",
      "'/abs/x.py' must be a relative path with no empty, '.' or '..' parts",
    ],
    [
      "a/../x.py",
      "'a/../x.py' must be a relative path with no empty, '.' or '..' parts",
    ],
    [
      "a\\b/x.py",
      "'a\\b/x.py' must be a relative path with no empty, '.' or '..' parts",
    ],
    [
      "**/tests/x.py",
      "'**/tests/x.py' must start with a directory name, not a wildcard",
    ],
    [
      "[ab]/x.py",
      "'[ab]/x.py' must start with a directory name, not a wildcard",
    ],
  ])("%s", (glob, problem) => {
    expect(globProblem(glob)).toBe(problem);
  });
});

describe("inputProblem", () => {
  it.each(["data/a.csv", "data/", "README.md", "app/[id]/page.tsx", "a b.md"])(
    "accepts %s",
    (path) => {
      expect(inputProblem(path)).toBeNull();
    },
  );
  it.each([
    "",
    " ",
    "/etc/x",
    "../x",
    "a//b",
    "./a",
    "a\\b",
    "C:/x",
    "a/*.csv",
  ])("refuses '%s'", (path) => {
    expect(inputProblem(path)).not.toBeNull();
  });
});

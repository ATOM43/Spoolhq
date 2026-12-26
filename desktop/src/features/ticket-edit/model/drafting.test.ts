import { describe, expect, it } from "vitest";

import { DaemonError } from "@/shared/api";

import { batchError, draftsOf, type DraftJob } from "./drafting";
import { globProblem, inputProblem } from "./form";

const job = (
  problems: {
    code: string;
    message: string;
    field: string;
    blocking?: boolean;
  }[],
) =>
  ({
    id: "j1",
    project: "demo",
    state: "succeeded",
    error: null,
    run_id: 1,
    drafts: [
      {
        ref: "D1",
        title: "A",
        scope: "",
        done_when: [],
        depends_on: ["T09"],
        estimate_h: 2,
        review_required: false,
        phase: -1,
        allow_deletions: ["backend/tests/test_items*.py"],
        inputs: ["data/runs"],
        screens: [],
        ui_shell: false,
        problems: problems.map((p) => ({ blocking: true, ...p })),
      },
    ],
  }) as DraftJob;

describe("draftsOf", () => {
  it("puts problems on form fields, and the rest in notes that don't block", () => {
    const [d] = draftsOf(
      job([
        {
          code: "unknown_dependency",
          message: "T09 doesn't exist",
          field: "depends_on",
        },
        { code: "cycle", message: "D1 → T09 → D1", field: "depends_on" },
        {
          code: "missing_done_when",
          message: "Add an item",
          field: "done_when",
        },
        { code: "schema", message: "phase: must be 0 or more", field: "phase" },
      ]),
    );
    expect(d?.problems).toEqual({
      dependsOn: "T09 doesn't exist; D1 → T09 → D1",
      doneWhen: "Add an item",
    });
    expect(d?.notes).toEqual(["Left out: phase: must be 0 or more"]);
    expect(d?.phase).toBeNull();
    expect(d?.allowDeletions).toEqual(["backend/tests/test_items*.py"]);
  });

  it("a problem that doesn't block is a warning at its field (T131)", () => {
    const [d] = draftsOf(
      job([
        {
          code: "unrunnable_command",
          message: 'item 1 names "just screenshots"',
          field: "done_when",
          blocking: false,
        },
      ]),
    );
    expect(d?.problems).toEqual({});
    expect(d?.warnings).toEqual({
      doneWhen: 'item 1 names "just screenshots"',
    });
    expect(d?.draft.inputs).toEqual(["data/runs"]);
  });

  it("keeps the globs when the daemon found a problem with them; the form checks each", () => {
    const [d] = draftsOf(
      job([
        {
          code: "broad_glob",
          message: "allow_deletions: '*.py' has no directory",
          field: "allow_deletions",
        },
      ]),
    );
    expect(d?.allowDeletions).toEqual(["backend/tests/test_items*.py"]);
    expect(d?.problems).toEqual({});
    expect(d?.notes).toEqual([]);
  });
});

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

describe("batchError", () => {
  const error = (field: string | null) =>
    new DaemonError({
      kind: "api",
      status: 422,
      code: "validation_error",
      message: "nope",
      field,
      etag: null,
      current: null,
    });

  it("names the draft and the form's field", () => {
    expect(batchError(error("tickets.2.estimate_h"))).toEqual({
      index: 2,
      field: "estimate",
      message: "nope",
    });
  });

  it("anything else goes on the form", () => {
    expect(batchError(error(null))).toEqual({
      index: null,
      field: "form",
      message: "nope",
    });
    expect(batchError(new Error("down"))).toEqual({
      index: null,
      field: "form",
      message: "down",
    });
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

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ProblemRow } from "./ProblemRow";

describe("problem row", () => {
  it.each([
    ["docs/ui/spec.md", "Goes against the UI spec"],
    ["docs/ui/screens/home.md", "Goes against the UI spec"],
    ["docs/ui/other.md", "Goes against a decision"],
    ["DECISIONS.md", "Goes against a decision"],
  ])("a clash with %s: %s", (file, label) => {
    const problem: Parameters<typeof ProblemRow>[0]["problem"] = {
      kind: "contradicts",
      weight: "main",
      file: "src/a.ts",
      location: "line 3",
      against: { file, location: "Colours" },
      problem: "blue",
      when: "always",
      fix: "red",
      covered_by: null,
    };
    render(
      <ul>
        <ProblemRow problem={problem} />
      </ul>,
    );
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FailureBadge } from "./Failure";

describe("FailureBadge", () => {
  it("shows the class as icon and label, the stop and the repair", () => {
    const { container } = render(
      <FailureBadge
        attempt={{
          failure: {
            kind: "format",
            failed: ["format", "lint"],
            fingerprint: "format:format,lint",
            stop: "no_progress",
          },
          repair: {
            command: "just fmt",
            status: "passed",
            files: ["a.tsx"],
            refused: null,
            gates_passed: false,
          },
        }}
      />,
    );
    expect(screen.getByText("Failed: Formatting")).toHaveAttribute(
      "title",
      "format, lint",
    );
    expect(screen.getByText("No progress")).toBeInTheDocument();
    expect(screen.getByText("Formatted by SpoolHQ")).toBeInTheDocument();
    expect(container.querySelectorAll("svg")).toHaveLength(3);
  });

  it.each([
    ["install", "Failed: Install"],
    ["smoke", "Failed: Smoke test"],
    ["merge_conflict", "Failed: Merge conflict"],
    ["provider_overloaded", "Failed: Provider overloaded"],
  ] as const)("labels the %s class", (kind, label) => {
    render(
      <FailureBadge
        attempt={{
          failure: { kind, failed: [kind], fingerprint: kind, stop: null },
          repair: null,
        }}
      />,
    );
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("shows nothing for an attempt that didn't fail", () => {
    const { container } = render(
      <FailureBadge attempt={{ failure: null, repair: null }} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

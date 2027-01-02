import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FailureBadge } from "./Failure";

describe("FailureBadge", () => {
  it("counts failed commands apart from denials, with their names (T98)", () => {
    render(
      <FailureBadge
        attempt={{
          commands: {
            failed: [
              { command: "just lint", exit_code: 1 },
              { command: "just test", exit_code: 2 },
            ],
            interrupted: [],
            denied: [],
            warnings: [],
          },
        }}
      />,
    );
    expect(screen.getByText("2 commands failed")).toBeInTheDocument();
    expect(
      screen.getByText(/just lint \(exit 1\), just test \(exit 2\)/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/denied/)).toBeNull();
  });

  it("names a bug's tests that pass without the fix (T146)", () => {
    render(
      <FailureBadge
        attempt={{
          failure: {
            kind: "bug_proof",
            failed: ["bug_proof"],
            fingerprint: "bug_proof:bug_proof",
            stop: null,
          },
        }}
      />,
    );
    expect(screen.getByText("Failed: Bug proof")).toBeInTheDocument();
  });

  it("warns when the agent couldn't run the project's checks (T128)", () => {
    const text =
      "The agent couldn't run just test: its packages weren't available offline";
    render(
      <FailureBadge
        attempt={{
          failure: null,
          repair: null,
          commands: {
            failed: [],
            interrupted: [],
            denied: [],
            warnings: [text],
          },
        }}
      />,
    );
    expect(screen.getByText(text).parentElement).toHaveClass("text-warning");
  });

  it("lists interrupted commands apart from failures, with their duration (T75)", () => {
    render(
      <FailureBadge
        attempt={{
          commands: {
            failed: [],
            interrupted: [
              { command: "just test", exit_code: 130, duration_s: 74.6 },
              { command: "just lint", exit_code: 143, duration_s: null },
            ],
            denied: [],
            warnings: [],
          },
        }}
      />,
    );
    const badge = screen.getByText("2 commands interrupted").parentElement;
    expect(badge).toHaveClass("text-warning");
    expect(badge).toHaveTextContent(
      "just test (exit 130, after 75 s), just lint (exit 143)",
    );
    expect(screen.queryByText(/failed/)).toBeNull();
  });

  it("shows a genuine denial in red, apart from failures", () => {
    render(
      <FailureBadge
        attempt={{
          commands: {
            failed: [],
            interrupted: [],
            denied: ["curl x"],
            warnings: [],
          },
        }}
      />,
    );
    const denied = screen.getByText("1 command denied").parentElement;
    expect(denied).toHaveClass("text-danger");
    expect(denied).toHaveTextContent("curl x");
    expect(screen.queryByText(/failed/)).toBeNull();
  });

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
    ["lockfile_edited", "Failed: Lockfile edited by the agent"],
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

  it("shows SpoolHQ's lock commit apart from the agent's work", () => {
    render(
      <FailureBadge
        attempt={{
          failure: null,
          repair: null,
          lock: {
            status: "locked",
            summary:
              "lockfiles written and committed by SpoolHQ · left-pad 1.3.0 in package.json · SpoolHQ commit 1a2b3c4",
            dependencies: [],
            files: ["pnpm-lock.yaml"],
            commit: "1a2b3c4d",
            approved_by: "user",
            command: "just lock",
          },
        }}
      />,
    );
    expect(screen.getByText("Locked by SpoolHQ")).toBeInTheDocument();
    expect(screen.getByText(/SpoolHQ commit 1a2b3c4/)).toBeInTheDocument();
  });

  it("lists the dependencies waiting for approval", () => {
    render(
      <FailureBadge
        attempt={{
          failure: null,
          repair: null,
          lock: {
            status: "awaiting_approval",
            summary:
              "new dependencies wait for your approval before locking · react-router 7.1.0 in package.json",
            dependencies: [],
            files: [],
            commit: null,
            approved_by: null,
            command: null,
          },
        }}
      />,
    );
    expect(screen.getByText("Dependencies wait for you")).toBeInTheDocument();
    expect(screen.getByText(/react-router 7.1.0/)).toBeInTheDocument();
  });

  it("shows nothing for an attempt that didn't fail", () => {
    const { container } = render(
      <FailureBadge attempt={{ failure: null, repair: null }} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

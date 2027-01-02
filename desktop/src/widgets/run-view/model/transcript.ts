import { DESCRIBE_STEPS } from "@/entities/project";
import { toolTarget, type RunEvent } from "@/entities/run";

/** One transcript row. All text in it is untrusted agent or tool output. */
export type Row =
  | { kind: "message"; seq: number; text: string }
  | {
      kind: "tool";
      seq: number;
      name: string;
      target: string;
      /** Seconds from the call to its result; null while it runs. */
      seconds: number | null;
      result: {
        text: string;
        lines: number;
        isError: boolean;
        /** A command's exit code, when the backend reports it (Codex, T98). */
        exitCode: number | null;
      } | null;
    }
  | { kind: "denied"; seq: number; tool: string; command: string }
  | {
      kind: "edit";
      seq: number;
      path: string;
      added: number | null;
      removed: number | null;
    }
  | { kind: "note"; seq: number; text: string }
  | {
      /** SpoolHQ ran the project's formatter on the attempt (T71): not the agent. */
      kind: "repair";
      seq: number;
      command: string;
      files: string[];
      refused: string | null;
      gatesPassed: boolean;
    };

const ROLES: Record<string, string> = {
  planner: "Planner",
  implementer: "Implementer",
  reviewer: "Reviewer",
};

const str = (value: unknown): string =>
  typeof value === "string" ? value : "";
const num = (value: unknown): number | null =>
  typeof value === "number" ? value : null;

const time = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** The transcript of the events, in order: tool results join their call. */
export function toRows(events: readonly RunEvent[]): Row[] {
  const rows: Row[] = [];
  const calls = new Map<string, { index: number; ts: string }>();
  for (const event of events) {
    const data = event.data;
    switch (event.type) {
      case "agent.message":
        rows.push({ kind: "message", seq: event.seq, text: str(data.text) });
        break;
      case "agent.tool_call":
        calls.set(str(data.id), { index: rows.length, ts: event.ts });
        rows.push({
          kind: "tool",
          seq: event.seq,
          name: str(data.name),
          target: toolTarget(str(data.input_summary)),
          seconds: null,
          result: null,
        });
        break;
      case "agent.tool_result": {
        const call = calls.get(str(data.id));
        const row = call ? rows[call.index] : undefined;
        if (call && row?.kind === "tool") {
          const ms = new Date(event.ts).getTime() - new Date(call.ts).getTime();
          rows[call.index] = {
            ...row,
            seconds: Math.max(ms, 0) / 1000,
            result: {
              text: str(data.text),
              lines: num(data.lines) ?? 0,
              isError: data.is_error === true,
              exitCode: num(data.exit_code),
            },
          };
        }
        break;
      }
      case "agent.denied":
        rows.push({
          kind: "denied",
          seq: event.seq,
          tool: str(data.tool),
          command: toolTarget(str(data.input_summary)),
        });
        break;
      case "agent.file_edit":
        rows.push({
          kind: "edit",
          seq: event.seq,
          path: str(data.path),
          added: num(data.added),
          removed: num(data.removed),
        });
        break;
      case "agent.warning":
        rows.push({
          kind: "note",
          seq: event.seq,
          text: `Skipped a line of agent output: ${str(data.text)}`,
        });
        break;
      case "agent.rate_limit":
        if (data.status === "allowed_warning") {
          rows.push({
            kind: "note",
            seq: event.seq,
            text: "Close to the usage limit",
          });
        }
        break;
      case "run.status":
        if (data.to === "paused" && typeof data.reset_at === "string") {
          rows.push({
            kind: "note",
            seq: event.seq,
            text: `Paused · ${typeof data.reason === "string" ? data.reason : "waiting"} · resumes ${time(data.reset_at)}`,
          });
        }
        break;
      case "run.phase":
        // The other phases have their own place: the steps and the panels.
        if (data.phase === "code_map") {
          rows.push({
            kind: "note",
            seq: event.seq,
            text: str(data.text).replace(/^\S+ · /, ""), // the ticket's id
          });
        }
        break;
      case "attempt.repair":
        rows.push({
          kind: "repair",
          seq: event.seq,
          command: str(data.command),
          files: Array.isArray(data.files) ? data.files.map(str) : [],
          refused: typeof data.refused === "string" ? data.refused : null,
          gatesPassed: data.gates_passed === true,
        });
        break;
      case "integrate": {
        const mark = num(data.coverage_mark);
        const before = num(data.coverage_mark_before);
        if (mark !== null) {
          rows.push({
            kind: "note",
            seq: event.seq,
            text:
              before === null
                ? `Coverage high-water mark set at ${String(mark)}%`
                : mark > before
                  ? `Coverage high-water mark rose from ${String(before)}% to ${String(mark)}%`
                  : `Coverage high-water mark moved from ${String(before)}% to ${String(mark)}%: an older merge left the window`,
          });
        }
        break;
      }
      case "coverage.reset": {
        const mark = num(data.coverage_mark);
        const reason = str(data.reason);
        rows.push({
          kind: "note",
          seq: event.seq,
          text: `You reset the coverage high-water mark from ${String(num(data.coverage_mark_before))}% to ${mark === null ? "none" : `${String(mark)}%`}${reason === "" ? "" : `: ${reason}`}`,
        });
        break;
      }
      case "agent.started":
        rows.push({
          kind: "note",
          seq: event.seq,
          text: `${ROLES[str(data.role)] ?? "Agent"} started: ${[str(data.model), str(data.effort)].filter(Boolean).join(" · ")}`,
        });
        break;
      case "attempt.started":
        rows.push({
          kind: "note",
          seq: event.seq,
          text: `Attempt ${String(num(data.number) ?? event.attempt ?? "")} started (${str(data.kind).replace("_", " ")})`,
        });
        break;
    }
  }
  return rows;
}

const TICKET_STEPS = [
  ["worktree", "Worktree"],
  ["implement", "Implement"],
  ["gates", "Gates"],
  ["review", "Review"],
  ["policy", "Policy"],
  ["integrate", "Integrate"],
] as const;

/** What a run of this kind goes through: each step and its title. */
export const stepsOf = (
  kind: string,
): readonly (readonly [string, string])[] =>
  kind === "describe" ? DESCRIBE_STEPS : TICKET_STEPS;

export type StepState = "pending" | "running" | "passed" | "failed" | "skipped";

/** Each step's state from the attempt's `step` events. A step before one that has
 * started counts as passed even without its own events (the worktree of attempt 2 was
 * made before attempt 1). */
export function stepStates(
  events: readonly RunEvent[],
  kind = "ticket",
): Record<string, StepState> {
  const steps = stepsOf(kind).map(([step]) => step);
  const states: Record<string, StepState> = Object.fromEntries(
    steps.map((step) => [step, "pending"]),
  );
  for (const event of events) {
    const step = steps.find((name) => name === event.data.step);
    const state = event.data.state;
    if (
      event.type === "step" &&
      step !== undefined &&
      (state === "running" ||
        state === "passed" ||
        state === "failed" ||
        state === "skipped")
    ) {
      states[step] = state;
    }
  }
  const last = steps.findLastIndex((step) => states[step] !== "pending");
  for (const step of steps.slice(0, Math.max(last, 0))) {
    if (states[step] === "pending") {
      states[step] = "passed";
    }
  }
  return states;
}

/** The squash commit of a merged run, from its `integrate` event. */
export function mergedCommit(events: readonly RunEvent[]): string | null {
  const event = events.findLast((e) => e.type === "integrate");
  const commit = event ? str(event.data.commit) : "";
  return commit === "" ? null : commit.slice(0, 7);
}

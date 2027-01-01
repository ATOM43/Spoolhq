import { toolTarget, type RunEvent } from "@/entities/run";

export type PlanStepState =
  "pending" | "running" | "passed" | "failed" | "skipped";

export interface PlanStep {
  name: "stack" | "setup" | "code_map" | "ui_spec" | "plan";
  label: string;
  state: PlanStepState;
  /** How often the step's agent was asked: 2 after an invalid answer. */
  tries: number;
  /** Null while the step waits, or when it was skipped at once. */
  startedAt: string | null;
  endedAt: string | null;
  /** Why the stack or UI spec that was there needed no new one: "unchanged, reused". */
  reused: string | null;
  /** What the code map's step does now, or why there is no map: untrusted text. */
  note: string | null;
}

const LABELS: readonly [PlanStep["name"], string][] = [
  ["stack", "Choosing the stack"],
  ["setup", "Finding the commands"],
  ["code_map", "Reading the code"],
  ["ui_spec", "Writing the UI spec"],
  ["plan", "Drafting tickets"],
];
const ENDED = new Set(["passed", "failed", "skipped"]);

/** The plan run's steps from its `step` events; every time is an event's own. The stack
 * is only a step in a project that has none yet, and the setup in code without a test command. */
export function planSteps(events: readonly RunEvent[]): PlanStep[] {
  const steps = LABELS.map(([name, label]) => {
    const step: PlanStep = {
      name,
      label,
      state: "pending",
      tries: 1,
      startedAt: null,
      endedAt: null,
      reused: null,
      note: null,
    };
    for (const { type, ts, data } of events) {
      if (type === "run.phase" && data.phase === name) {
        step.note = typeof data.text === "string" ? data.text : null;
      }
      if (type !== "step" || data.step !== name) {
        continue;
      }
      const state = String(data.state);
      if (state === "running") {
        step.startedAt ??= ts;
      } else if (ENDED.has(state)) {
        step.endedAt = ts;
      } else {
        continue;
      }
      step.state = state as PlanStepState;
      step.tries = typeof data.attempt === "number" ? data.attempt : 1;
      step.reused = typeof data.reused === "string" ? data.reused : null;
    }
    if (step.state === "passed") {
      step.note = null;
    }
    return step;
  });
  return steps.filter(
    (s) => !["stack", "setup"].includes(s.name) || s.state !== "pending",
  );
}

export interface Activity {
  seq: number;
  /** "Read backend/app/models.py": untrusted text. */
  text: string;
  at: string;
}

const SHOWN = 5;

/** The last tool calls since `since`, newest first, with paths relative to `repo`. */
export function latestActivity(
  events: readonly RunEvent[],
  since: string,
  repo: string | null | undefined,
): Activity[] {
  return events
    .filter((event) => event.type === "agent.tool_call" && event.ts >= since)
    .slice(-SHOWN)
    .reverse()
    .map((event) => {
      const summary = event.data.input_summary;
      const target = toolTarget(typeof summary === "string" ? summary : "");
      const inside =
        repo &&
        target.startsWith(repo) &&
        /[\\/]/.test(target[repo.length] ?? "")
          ? target.slice(repo.length + 1)
          : target;
      const name = typeof event.data.name === "string" ? event.data.name : "";
      return { seq: event.seq, text: `${name} ${inside}`.trim(), at: event.ts };
    });
}

const seconds = (ms: number) => Math.max(Math.floor(ms / 1000), 0);
const two = (n: number) => String(n).padStart(2, "0");

/** "0:04", "4:12", "1:02:03". */
export function clock(ms: number): string {
  const all = seconds(ms);
  const [h, m, s] = [
    Math.floor(all / 3600),
    Math.floor(all / 60) % 60,
    all % 60,
  ];
  return h > 0 ? `${String(h)}:${two(m)}:${two(s)}` : `${String(m)}:${two(s)}`;
}

/** "4 s ago", "1 min 20 s ago". */
export function secondsAgo(ms: number): string {
  const all = seconds(ms);
  return all < 60
    ? `${String(all)} s ago`
    : `${String(Math.floor(all / 60))} min ${String(all % 60)} s ago`;
}

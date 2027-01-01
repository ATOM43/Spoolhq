import type { DescribeJob } from "@/entities/project";

export const STEPS: [DescribeJob["step"], string][] = [
  ["graphify", "Getting Graphify"],
  ["code_map", "Mapping the code"],
  ["read", "Reading the project"],
];

export const stepIndex = (job: DescribeJob) =>
  STEPS.findIndex(([step]) => step === job.step);

/** The running step, for a screen reader: "Step 2 of 3: Mapping the code". */
export function stepLine(job: DescribeJob): string {
  const index = stepIndex(job);
  return `Step ${String(index + 1)} of ${String(STEPS.length)}: ${STEPS[index]?.[1] ?? ""}`;
}

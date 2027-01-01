import { DESCRIBE_STEPS, type DescribeJob } from "@/entities/project";

export const stepIndex = (job: DescribeJob) =>
  DESCRIBE_STEPS.findIndex(([step]) => step === job.step);

/** The running step, for a screen reader: "Step 2 of 3: Mapping the code". */
export function stepLine(job: DescribeJob): string {
  const index = stepIndex(job);
  return `Step ${String(index + 1)} of ${String(DESCRIBE_STEPS.length)}: ${DESCRIBE_STEPS[index]?.[1] ?? ""}`;
}

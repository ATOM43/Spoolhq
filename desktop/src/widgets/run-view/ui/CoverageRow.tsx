import {
  CircleCheck,
  CircleMinus,
  CircleX,
  type LucideIcon,
} from "lucide-react";

import type { CoverageReport } from "@/entities/run";
import { cn } from "@/shared/lib";

const LOOK: Record<
  CoverageReport["state"],
  { icon: LucideIcon; tone: string; label: string }
> = {
  passed: {
    icon: CircleCheck,
    tone: "text-success",
    label: "Coverage passed",
  },
  failed: { icon: CircleX, tone: "text-danger", label: "Coverage failed" },
  not_checked: {
    icon: CircleMinus,
    tone: "text-ink-muted",
    label: "Coverage not checked",
  },
};

/** At most two decimals, as the daemon measures: 98.8, 99.25, 85. */
const number = (value: number) => String(Math.round(value * 100) / 100);

/** Which merges the mark is the best of; null for a check from before the window. */
const span = (merges: number | null | undefined) =>
  merges == null
    ? null
    : merges === 1
      ? " (the last merge)"
      : ` (best of the last ${String(merges)} merges)`;

/**
 * The test guard's coverage check, under its row: the numbers it compared and how much
 * room was left, or the daemon's line when nothing was measured.
 */
export function CoverageRow({ check }: { check: CoverageReport }) {
  const { icon: Icon, tone, label } = LOOK[check.state];
  const { measured, mark, lowest } = check;
  return (
    <div
      role="group"
      aria-label="Coverage"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 pb-2 pl-9 text-xs"
    >
      <span className={cn("flex items-center gap-1", tone)}>
        <Icon aria-hidden className="size-4" />
        {label}
      </span>
      {measured === null ? (
        <span className="min-w-0 text-ink-muted">{check.text}</span>
      ) : (
        <>
          <span>
            {check.state === "passed"
              ? `${number(measured - lowest)} points to spare`
              : `needs at least ${number(lowest)}%`}
          </span>
          <span className="text-ink-muted">Measured {number(measured)}%</span>
          <span className="text-ink-muted">
            High-water mark {mark === null ? "none yet" : `${number(mark)}%`}
            {mark !== null && span(check.merges)}
          </span>
          <span className="text-ink-muted">
            Tolerance {number(check.tolerance)} points
          </span>
          <span className="text-ink-muted">Floor {number(check.floor)}%</span>
        </>
      )}
    </div>
  );
}

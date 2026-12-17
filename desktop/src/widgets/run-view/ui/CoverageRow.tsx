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
        <span className="text-ink-muted">{check.text}</span>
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

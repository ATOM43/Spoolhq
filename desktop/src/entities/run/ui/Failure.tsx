import {
  Bug,
  CircleAlert,
  ClipboardCheck,
  FlaskConical,
  Flame,
  GitMerge,
  Gauge,
  KeyRound,
  ListX,
  ServerCrash,
  Package,
  MessageSquareWarning,
  Paintbrush,
  Percent,
  Repeat,
  Ruler,
  ShieldAlert,
  ShieldX,
  WandSparkles,
  type LucideIcon,
} from "lucide-react";

import type { RunAttempt } from "../model/queries";

type Kind = NonNullable<RunAttempt["failure"]>["kind"];

const KINDS: Record<Kind, { icon: LucideIcon; label: string }> = {
  install: { icon: Package, label: "Install" },
  format: { icon: Paintbrush, label: "Formatting" },
  lint: { icon: ListX, label: "Lint" },
  test: { icon: FlaskConical, label: "Tests" },
  coverage: { icon: Percent, label: "Coverage" },
  file_size: { icon: Ruler, label: "File size" },
  secret_scan: { icon: KeyRound, label: "Secret scan" },
  test_guard: { icon: ShieldAlert, label: "Test guard" },
  smoke: { icon: Flame, label: "Smoke test" },
  acceptance: { icon: ClipboardCheck, label: "Acceptance" },
  review: { icon: MessageSquareWarning, label: "Review" },
  agent_error: { icon: Bug, label: "Agent error" },
  usage_limited: { icon: Gauge, label: "Usage limit" },
  provider_overloaded: { icon: ServerCrash, label: "Provider overloaded" },
  policy_denied: { icon: ShieldX, label: "Denied by policy" },
  merge_conflict: { icon: GitMerge, label: "Merge conflict" },
  unknown: { icon: CircleAlert, label: "Unknown failure" },
};

/** What a failed attempt failed on (T71), always an icon and its label; with the
 * no-progress stop and SpoolHQ's formatting repair when the attempt had them. */
export function FailureBadge({
  attempt,
}: {
  attempt: Pick<RunAttempt, "failure" | "repair">;
}) {
  const { failure, repair } = attempt;
  if (!failure && !repair) {
    return null;
  }
  const kind = failure ? KINDS[failure.kind] : null;
  return (
    <span className="flex flex-wrap items-center gap-2 text-sm">
      {kind && failure ? (
        <span
          className="flex items-center gap-1 font-medium text-danger"
          title={failure.failed.join(", ")}
        >
          <kind.icon aria-hidden className="size-4" />
          Failed: {kind.label}
        </span>
      ) : null}
      {failure?.stop === "no_progress" ? (
        <span className="flex items-center gap-1 font-medium text-warning">
          <Repeat aria-hidden className="size-4" />
          No progress
        </span>
      ) : null}
      {repair ? (
        <span className="flex items-center gap-1 text-ink-muted">
          <WandSparkles aria-hidden className="size-4" />
          Formatted by SpoolHQ
        </span>
      ) : null}
    </span>
  );
}

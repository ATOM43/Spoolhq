import {
  Bug,
  BugOff,
  CircleAlert,
  CircleX,
  ClipboardCheck,
  FlaskConical,
  FileLock,
  Flame,
  GitMerge,
  History,
  Gauge,
  KeyRound,
  ListX,
  Lock,
  ServerCrash,
  PanelsTopLeft,
  Package,
  PackageCheck,
  PackageMinus,
  PackagePlus,
  PackageX,
  MessageSquareWarning,
  Paintbrush,
  Percent,
  Repeat,
  Ruler,
  ShieldAlert,
  ShieldX,
  TimerOff,
  TriangleAlert,
  WandSparkles,
  type LucideIcon,
} from "lucide-react";

import type { RunAttempt } from "../model/queries";

type Kind = NonNullable<RunAttempt["failure"]>["kind"];
type LockStatus = NonNullable<RunAttempt["lock"]>["status"];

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
  ui_shell: { icon: PanelsTopLeft, label: "App shell" },
  acceptance: { icon: ClipboardCheck, label: "Acceptance" },
  bug_proof: { icon: BugOff, label: "Bug proof" },
  review: { icon: MessageSquareWarning, label: "Review" },
  agent_error: { icon: Bug, label: "Agent error" },
  usage_limited: { icon: Gauge, label: "Usage limit" },
  provider_overloaded: { icon: ServerCrash, label: "Provider overloaded" },
  policy_denied: { icon: ShieldX, label: "Denied by policy" },
  merge_conflict: { icon: GitMerge, label: "Merge conflict" },
  lockfile_edited: { icon: FileLock, label: "Lockfile edited by the agent" },
  unknown: { icon: CircleAlert, label: "Unknown failure" },
};

/** What SpoolHQ did with the attempt's dependencies (T97). */
const LOCKS: Record<LockStatus, { icon: LucideIcon; label: string }> = {
  lockfile_edited: { icon: FileLock, label: "Lockfile put back by SpoolHQ" },
  unpinned: { icon: PackageX, label: "Dependency not pinned" },
  no_lock_command: { icon: PackageX, label: "No lock command" },
  awaiting_approval: { icon: PackagePlus, label: "Dependencies wait for you" },
  approved: { icon: PackageCheck, label: "Dependencies approved" },
  declined: { icon: PackageMinus, label: "Dependencies declined" },
  lock_failed: { icon: PackageX, label: "Lock failed" },
  locked: { icon: Lock, label: "Locked by SpoolHQ" },
  restored: { icon: History, label: "Lockfiles restored from main" },
  cargo_restored: { icon: History, label: "Cargo.lock put back by SpoolHQ" },
};

const count = (n: number, what: string) =>
  `${String(n)} ${n === 1 ? "command" : "commands"} ${what}`;

/** What a failed attempt failed on (T71), always an icon and its label; with the
 * no-progress stop, SpoolHQ's formatting repair and its dependency step (lock commit,
 * approval, restore: SpoolHQ's own, not the agent's) when the attempt had them; and the
 * agent's commands that failed apart from those genuinely denied (T98) and those a
 * signal interrupted before they finished, with how long they ran (T75); and a warning
 * when it couldn't run the project's checks at all (T128). */
export function FailureBadge({
  attempt,
}: {
  attempt: Pick<RunAttempt, "failure" | "repair" | "lock" | "commands">;
}) {
  const { failure, repair, lock } = attempt;
  const failed = attempt.commands?.failed ?? [];
  const denied = attempt.commands?.denied ?? [];
  const interrupted = attempt.commands?.interrupted ?? [];
  const warnings = attempt.commands?.warnings ?? [];
  if (
    !failure &&
    !repair &&
    !lock &&
    !failed.length &&
    !denied.length &&
    !interrupted.length &&
    !warnings.length
  ) {
    return null;
  }
  const kind = failure ? KINDS[failure.kind] : null;
  const locked = lock ? LOCKS[lock.status] : null;
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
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
      {failed.length ? (
        <span className="flex min-w-0 items-center gap-1 text-ink-muted">
          <CircleX aria-hidden className="size-4 shrink-0" />
          <span className="shrink-0 font-medium">
            {count(failed.length, "failed")}
          </span>
          <code className="truncate font-mono text-xs">
            ·{" "}
            {failed
              .map(({ command, exit_code }) =>
                exit_code === null
                  ? command
                  : `${command} (exit ${String(exit_code)})`,
              )
              .join(", ")}
          </code>
        </span>
      ) : null}
      {interrupted.length ? (
        <span
          className="flex min-w-0 items-center gap-1 text-warning"
          title="Ended by a signal before finishing; the time is SpoolHQ's clock"
        >
          <TimerOff aria-hidden className="size-4 shrink-0" />
          <span className="shrink-0 font-medium">
            {count(interrupted.length, "interrupted")}
          </span>
          <code className="truncate font-mono text-xs">
            ·{" "}
            {interrupted
              .map(
                ({ command, exit_code, duration_s }) =>
                  `${command} (exit ${String(exit_code)}${
                    duration_s == null
                      ? ""
                      : `, after ${String(Math.round(duration_s))} s`
                  })`,
              )
              .join(", ")}
          </code>
        </span>
      ) : null}
      {denied.length ? (
        <span className="flex min-w-0 items-center gap-1 text-danger">
          <ShieldX aria-hidden className="size-4 shrink-0" />
          <span className="shrink-0 font-medium">
            {count(denied.length, "denied")}
          </span>
          <code className="truncate font-mono text-xs">
            · {denied.join(", ")}
          </code>
        </span>
      ) : null}
      {warnings.map((text) => (
        <span
          key={text}
          className="flex min-w-0 items-center gap-1 font-medium text-warning"
        >
          <TriangleAlert aria-hidden className="size-4 shrink-0" />
          <span className="min-w-0">{text}</span>
        </span>
      ))}
      {repair ? (
        <span className="flex items-center gap-1 text-ink-muted">
          <WandSparkles aria-hidden className="size-4" />
          Formatted by SpoolHQ
        </span>
      ) : null}
      {locked && lock ? (
        <span className="flex min-w-0 items-center gap-1 text-ink-muted">
          <locked.icon aria-hidden className="size-4 shrink-0" />
          <span className="shrink-0 font-medium">{locked.label}</span>
          <span className="min-w-0">· {lock.summary}</span>
        </span>
      ) : null}
    </span>
  );
}

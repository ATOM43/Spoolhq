import {
  CircleAlert,
  CircleCheck,
  CirclePause,
  CircleSlash,
  CircleX,
  Eye,
  Repeat,
} from "lucide-react";
import type { ReactNode } from "react";

import type { RunDetail } from "@/entities/run";
import { Button } from "@/shared/ui";

const time = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

const sentence = (text: string | null): string =>
  text ? text.charAt(0).toUpperCase() + text.slice(1) : "";

/**
 * The end of a run and its next action (screens spec, Run tab): merged (with the next
 * ticket when one started), blocked (Unblock), needs approval (Review), paused (it resumes
 * by itself, or waits for the user), cancelled (Run next) or interrupted (Resume, Discard).
 */
export function ResultPanel({
  run,
  commit,
  next,
  onViewNext,
  onOpenTicket,
  runNext,
}: {
  run: RunDetail;
  /** The squash commit's short sha, once merged. */
  commit: string | null;
  /** The ticket of the run that started after this one, if any. */
  next: string | null;
  onViewNext: () => void;
  onOpenTicket: (id: string) => void;
  /** The caller's buttons for a cancelled or interrupted run. */
  runNext: ReactNode;
}) {
  const open = () => {
    onOpenTicket(run.ticket_id);
  };
  switch (run.status) {
    case "done":
      return (
        <Result icon={<CircleCheck />} tone="text-success">
          <span>{commit ? `Merged as ${commit}` : "Merged"}</span>
          {next ? (
            <>
              <span className="text-ink-muted">· Next: {next} started</span>
              <Button size="sm" variant="outline" onClick={onViewNext}>
                View {next}
              </Button>
            </>
          ) : null}
        </Result>
      );
    case "blocked":
      if (run.attempts.at(-1)?.failure?.stop === "no_progress") {
        // Not a dead end: unblocking with a note starts a fresh round of attempts.
        return (
          <Result icon={<Repeat />} tone="text-warning">
            <span className="min-w-0">
              Stopped, no progress: {run.reason ?? ""}
            </span>
            <span className="text-ink-muted">
              Say what should change and unblock it.
            </span>
            <Button size="sm" onClick={open}>
              Unblock with a note
            </Button>
          </Result>
        );
      }
      return (
        <Result icon={<CircleX />} tone="text-danger">
          <span className="min-w-0">
            Blocked: {run.reason ?? "no reason recorded"}
          </span>
          <Button size="sm" onClick={open}>
            Unblock
          </Button>
        </Result>
      );
    case "awaiting_approval":
      return (
        <Result icon={<Eye />} tone="text-warning">
          <span className="min-w-0">
            Needs approval: {run.reason ?? "a person decides"}
          </span>
          <Button size="sm" onClick={open}>
            Review
          </Button>
        </Result>
      );
    case "paused":
      return (
        <Result icon={<CirclePause />} tone="text-warning">
          <span className="min-w-0">
            Paused{run.reason ? `: ${sentence(run.reason)}` : ""}
            {run.reset_at ? ` · resumes ${time(run.reset_at)}` : ""}
          </span>
          <span className="text-ink-muted">
            {run.reset_at
              ? "The run continues by itself."
              : "Resume it when you're ready"}
          </span>
        </Result>
      );
    case "cancelled":
      return (
        <Result icon={<CircleSlash />} tone="text-ink-muted">
          <span>Cancelled</span>
          {runNext}
        </Result>
      );
    default:
      return (
        <Result icon={<CircleAlert />} tone="text-warning">
          <span className="min-w-0">
            Interrupted{run.reason ? `: ${sentence(run.reason)}` : ""}
          </span>
          {runNext}
        </Result>
      );
  }
}

function Result({
  icon,
  tone,
  children,
}: {
  icon: ReactNode;
  tone: string;
  children: ReactNode;
}) {
  return (
    <div
      role="status"
      className="flex min-w-0 flex-wrap items-center gap-2 text-sm font-medium"
    >
      <span className={`flex items-center [&_svg]:size-4 ${tone}`} aria-hidden>
        {icon}
      </span>
      {children}
    </div>
  );
}

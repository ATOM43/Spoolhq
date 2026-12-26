import {
  Archive,
  Bot,
  FlaskConicalOff,
  CirclePause,
  FileX,
  GitMerge,
  OctagonX,
  ShieldOff,
  SquareTerminal,
  UserRound,
  UserRoundCheck,
  UserRoundX,
  type LucideIcon,
} from "lucide-react";

import type { HistoryEntry, TicketDetail } from "@/entities/ticket";
import { cn, formatTime, timeAgo } from "@/shared/lib";
import { Button } from "@/shared/ui";

const LOOK: Record<HistoryEntry["kind"], { icon: LucideIcon; tone: string }> = {
  gates_failed: { icon: SquareTerminal, tone: "text-danger" },
  review_rejected: { icon: FileX, tone: "text-danger" },
  blocked: { icon: OctagonX, tone: "text-danger" },
  resolver: { icon: Bot, tone: "text-warning" },
  unblocked: { icon: UserRound, tone: "text-ink-muted" },
  approved: { icon: UserRoundCheck, tone: "text-ink-muted" },
  rejected: { icon: UserRoundX, tone: "text-ink-muted" },
  waived: { icon: ShieldOff, tone: "text-warning" },
  case_withdrawn: { icon: FlaskConicalOff, tone: "text-ink-muted" },
  paused: { icon: CirclePause, tone: "text-warning" },
  merged: { icon: GitMerge, tone: "text-success" },
  cancelled: { icon: Archive, tone: "text-ink-muted" },
  discarded: { icon: Archive, tone: "text-ink-muted" },
};

/** What happened to the ticket over all its runs (T116), oldest first: one line per
 * entry, opening to its texts, which are untrusted and always plain text. */
export function HistorySection({
  detail,
  onShowRun,
}: {
  detail: TicketDetail;
  onShowRun: (attempt?: { runId: number; attempt: number }) => void;
}) {
  const { history, history_hidden: hidden } = detail;
  if (history.every((entry) => entry.kind === "merged")) {
    return (
      <p className="text-sm text-ink-muted">
        Nothing unusual happened: no blocks, no rejections.
      </p>
    );
  }
  const lastRejected = history.findLast((e) => e.kind === "review_rejected");
  return (
    <>
      {hidden > 0 ? (
        <p className="text-sm text-ink-muted">
          {hidden} older {hidden === 1 ? "entry is" : "entries are"} hidden.
        </p>
      ) : null}
      <ol className="flex flex-col divide-y rounded-md border text-sm">
        {history.map((entry, index) => (
          // Its place in the whole history, which only grows at the end.
          <li key={hidden + index}>
            <Entry
              entry={entry}
              earlier={entry.run_id !== detail.run?.id}
              open={
                entry.kind === "resolver" ||
                entry.kind === "waived" ||
                entry === lastRejected
              }
              onShowRun={onShowRun}
            />
          </li>
        ))}
      </ol>
    </>
  );
}

function Entry({
  entry,
  earlier,
  open,
  onShowRun,
}: {
  entry: HistoryEntry;
  earlier: boolean;
  open: boolean;
  onShowRun: (attempt?: { runId: number; attempt: number }) => void;
}) {
  const { icon: Icon, tone } = LOOK[entry.kind];
  const { attempt, run_id: runId } = entry;
  return (
    <details open={open}>
      <summary className="cursor-pointer px-3 py-2 outline-none hover:bg-surface-sunken focus-visible:ring-[3px] focus-visible:ring-accent/50">
        <Icon aria-hidden className={cn("mr-1.5 inline size-4", tone)} />
        <span className="font-medium break-words">{entry.title}</span>
        {earlier ? (
          <span className="ml-2 rounded-sm bg-surface-sunken px-1.5 text-xs text-ink-muted">
            Run {runId}
          </span>
        ) : null}
        <time
          dateTime={entry.ts}
          title={formatTime(entry.ts)}
          className="ml-2 text-xs text-ink-muted"
        >
          {timeAgo(entry.ts)}
        </time>
      </summary>
      <div className="flex flex-col gap-2 px-3 pb-3">
        <dl className="flex max-h-80 flex-col gap-2 overflow-y-auto">
          {entry.texts.map(({ label, text }, index) => (
            <div key={index}>
              <dt className="break-words text-ink-muted">{label}</dt>
              <dd className="break-words whitespace-pre-wrap">{text}</dd>
            </div>
          ))}
        </dl>
        {attempt !== null ? (
          <Button
            variant="link"
            size="sm"
            className="self-start px-0"
            onClick={() => {
              onShowRun({ runId, attempt });
            }}
          >
            <SquareTerminal aria-hidden />
            Show attempt {attempt} in the Run tab
          </Button>
        ) : null}
      </div>
    </details>
  );
}

import {
  CircleCheck,
  CircleDashed,
  CircleX,
  Eye,
  LoaderCircle,
  RotateCw,
  type LucideIcon,
} from "lucide-react";

import {
  isFollowUp,
  ProblemRow,
  useArtifact,
  useLiveStamps,
  type ArtifactStamps,
} from "@/entities/run";
import type { TicketAttempt } from "@/entities/ticket";
import { cn } from "@/shared/lib";
import { Button } from "@/shared/ui";

import { gatesLine, reviewLine, type CheckTone } from "../model/summary";

const LOOK: Record<CheckTone, { icon: LucideIcon; tone: string }> = {
  passed: { icon: CircleCheck, tone: "text-success" },
  failed: { icon: CircleX, tone: "text-danger" },
  waiting: { icon: Eye, tone: "text-warning" },
  pending: {
    icon: LoaderCircle,
    tone: "text-ink-muted motion-safe:animate-spin",
  },
  none: { icon: CircleDashed, tone: "text-ink-muted" },
};

const NO_STAMPS: ArtifactStamps = { gates: 0, review: 0, diff: 0 };

interface Props {
  project: string;
  attempt: TicketAttempt;
}

/** An attempt's gate and review summary, one line each (icon + text), then its follow-ups. The running
 * attempt follows its live events, so a report written later replaces "waiting". */
export function AttemptChecks(props: Props) {
  return props.attempt.status === "running" ? (
    <LiveChecks {...props} />
  ) : (
    <Checks {...props} stamps={NO_STAMPS} />
  );
}

function LiveChecks(props: Props) {
  const { project, attempt } = props;
  const stamps = useLiveStamps(project, attempt.run_id, attempt.number);
  return <Checks {...props} stamps={stamps} />;
}

function Checks({
  project,
  attempt,
  stamps,
}: Props & { stamps: ArtifactStamps }) {
  const running = attempt.status === "running";
  const gates = useArtifact(
    "gates",
    project,
    attempt.run_id,
    attempt.number,
    stamps.gates,
  );
  const review = useArtifact(
    "review",
    project,
    attempt.run_id,
    attempt.number,
    stamps.review,
  );
  if (gates.isPending || review.isPending) {
    return <p className="text-xs text-ink-muted">Loading the checks…</p>;
  }
  if (gates.isError || review.isError) {
    return (
      <div role="alert" className="flex items-center gap-2 text-xs">
        <span className="text-danger">
          Couldn't load the checks: {(gates.error ?? review.error)?.message}
        </span>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void gates.refetch();
            void review.refetch();
          }}
        >
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  }
  const followUps = review.data?.product_problems?.filter(isFollowUp) ?? [];
  return (
    <>
      <ul
        aria-label={`Attempt ${String(attempt.number)} checks`}
        className="flex flex-col gap-0.5 text-xs"
      >
        {[
          gatesLine(gates.data ?? null, running, attempt.never_started),
          reviewLine(review.data ?? null, running),
        ].map(({ tone, text }) => {
          const { icon: Icon, tone: colour } = LOOK[tone];
          return (
            <li key={text} className="flex items-center gap-1.5">
              <Icon aria-hidden className={cn("size-3.5 shrink-0", colour)} />
              {text}
            </li>
          );
        })}
      </ul>
      {followUps.length > 0 ? (
        <ul
          aria-label="Follow-ups"
          className="mt-2 flex flex-col divide-y rounded-md border"
        >
          {followUps.map((problem, index) => (
            <ProblemRow key={index} problem={problem} />
          ))}
        </ul>
      ) : null}
    </>
  );
}

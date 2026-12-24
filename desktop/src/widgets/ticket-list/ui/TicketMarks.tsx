import {
  CircleQuestionMark,
  FilePenLine,
  SearchCheck,
  UserRound,
  type LucideIcon,
} from "lucide-react";

import type { Ticket } from "@/entities/ticket";
import { cn } from "@/shared/lib";

type Mark = NonNullable<Ticket["activity"]>["marks"][number];

const LOOK: Record<Mark, { icon: LucideIcon; label: string; warns: boolean }> =
  {
    resolver: { icon: FilePenLine, label: "Changed by resolver", warns: true },
    unverified: {
      icon: CircleQuestionMark,
      label: "Merged unverified",
      warns: true,
    },
    unblocked: { icon: UserRound, label: "Unblocked by you", warns: false },
    review_fixed: {
      icon: SearchCheck,
      label: "Fixed after review",
      warns: false,
    },
  };
const SHOWN = 2;

/** Who stepped in on a ticket (T116): at most two chips in the daemon's order, then `+n`. */
export function TicketMarks({
  marks,
  done,
}: {
  marks: readonly Mark[];
  done: boolean;
}) {
  const label = (mark: Mark) =>
    mark === "resolver" && done ? "Fixed by resolver" : LOOK[mark].label;
  const rest = marks.slice(SHOWN).map(label).join(", ");
  return (
    <>
      {marks.slice(0, SHOWN).map((mark) => {
        const { icon: Icon, warns } = LOOK[mark];
        return (
          <span
            key={mark}
            className={cn(
              "inline-flex items-center gap-1 rounded-sm px-1.5 text-xs",
              warns
                ? "bg-warning/10 text-warning"
                : "bg-surface-sunken text-ink-muted",
            )}
          >
            <Icon aria-hidden className="size-3" />
            {label(mark)}
          </span>
        );
      })}
      {rest ? (
        <span
          title={rest}
          className="rounded-sm bg-surface-sunken px-1.5 text-xs text-ink-muted"
        >
          <span aria-hidden>+{marks.length - SHOWN}</span>
          <span className="sr-only">{rest}</span>
        </span>
      ) : null}
    </>
  );
}
